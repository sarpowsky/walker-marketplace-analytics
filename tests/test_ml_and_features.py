"""Walker Basic Info metrics and the ML leakage controls.

The leakage tests are the important ones here: a leak would not raise an error,
it would just silently inflate the score.
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
import pytest

from walker_analytics import config as cfg, ml, walker_info


@pytest.fixture
def toy():
    """Three walkers with deliberately different shapes."""
    walkers = pd.DataFrame(
        {
            "walker_id": ["active", "lapsed", "ghost"],
            "gender": ["Female", "Male", "Other"],
            "signup_time": pd.to_datetime(["2020-06-01", "2020-01-01", "2020-05-01"]),
            "walker_province": ["İstanbul"] * 3,
            "walker_district": ["Kadıköy", "Beşiktaş", "Şişli"],
            "walker_neighborhood": [None, None, None],
        }
    )
    walks = pd.DataFrame(
        {
            "walk_id": ["w1", "w2", "w3", "w4"],
            "walker_id": ["active", "active", "active", "lapsed"],
            "walking_id": ["o1", "o2", "o3", "o4"],
            "checkin_time": pd.to_datetime(
                ["2021-02-20 08:00", "2021-02-22 08:00", "2021-02-24 08:00", "2020-02-01 08:00"]
            ),
            "district": ["Kadıköy", "Kadıköy", "Beşiktaş", "Beşiktaş"],
        }
    )
    walks["walk_date"] = walks["checkin_time"].dt.normalize()
    demands = pd.DataFrame(
        {
            "order_id": ["o1", "o2", "oX"],
            "walker_id": ["active", "active", "active"],
            "demand_time": pd.to_datetime(["2021-02-19", "2021-02-21", "2021-02-25"]),
        }
    )
    return walkers, walks, demands


class TestWalkerBasicInfo:
    def test_one_row_per_roster_walker(self, toy):
        info = walker_info.build_walker_basic_info(*toy)
        assert len(info) == 3
        assert set(info.index) == {"active", "lapsed", "ghost"}

    def test_walker_with_no_activity_is_flagged(self, toy):
        info = walker_info.build_walker_basic_info(*toy)
        assert info.loc["ghost", "didDemandOrWalk"] == "No"
        assert info.loc["active", "didDemandOrWalk"] == "Yes"

    def test_counts_are_zero_not_null_for_inactive_walkers(self, toy):
        info = walker_info.build_walker_basic_info(*toy)
        assert info.loc["ghost", "totalWalks"] == 0
        assert info.loc["ghost", "totalDemandCount"] == 0

    def test_timestamps_stay_null_for_inactive_walkers(self, toy):
        """'No first walk' is not a date, and must not become epoch zero."""
        info = walker_info.build_walker_basic_info(*toy)
        assert pd.isna(info.loc["ghost", "firstWalkTime"])
        assert pd.isna(info.loc["ghost", "lifetime"])

    def test_no_division_by_zero(self, toy):
        info = walker_info.build_walker_basic_info(*toy)
        assert not np.isinf(info["walkFrequency"].fillna(0)).any()
        assert not np.isinf(info["dailyWalkAverage"].fillna(0)).any()

    def test_district_count_is_distinct(self, toy):
        info = walker_info.build_walker_basic_info(*toy)
        assert info.loc["active", "differentDistrictCount"] == 2

    def test_active_day_count_deduplicates_same_day_walks(self, toy):
        walkers, walks, demands = toy
        walks = pd.concat([walks, walks.iloc[[0]].assign(walk_id="w5")], ignore_index=True)
        info = walker_info.build_walker_basic_info(walkers, walks, demands)
        assert info.loc["active", "totalWalks"] == 4
        assert info.loc["active", "totalActiveDayCount"] == 3

    def test_activity_tag_counts_bidding_as_activity(self, toy):
        info = walker_info.build_walker_basic_info(*toy)
        assert info.loc["active", "activityTag"] == "Active"
        assert info.loc["lapsed", "activityTag"] == "NotActive"

    def test_spec_columns_are_present_and_ordered(self, toy):
        info = walker_info.build_walker_basic_info(*toy)
        assert list(info.columns) == walker_info.SPEC_COLUMNS


class TestLabelConstruction:
    def test_label_is_1_when_no_future_activity(self, toy):
        _, walks, demands = toy
        cutoff = dt.datetime(2021, 2, 25)
        index = pd.Index(["active", "lapsed"])
        label = ml.build_label(walks, demands, index, cutoff)
        assert label["lapsed"] == 1

    def test_label_is_0_when_a_bid_occurs_in_the_window(self, toy):
        """A demand counts as activity, matching the activityTag definition."""
        _, walks, demands = toy
        cutoff = dt.datetime(2021, 2, 25)
        label = ml.build_label(walks, demands, pd.Index(["active"]), cutoff)
        assert label["active"] == 0


class TestLeakageControls:
    """These are the tests that matter most in this file."""

    def test_features_ignore_everything_after_the_cutoff(self, toy):
        walkers, walks, demands = toy
        cutoff = dt.datetime(2021, 2, 21)

        before = ml.build_features(walks, demands, walkers, cutoff)

        # Add a walk and a bid AFTER the cutoff; features must not move.
        future_walk = walks.iloc[[0]].assign(
            walk_id="future", checkin_time=pd.Timestamp("2021-02-28"),
            walk_date=pd.Timestamp("2021-02-28"),
        )
        future_bid = demands.iloc[[0]].assign(
            order_id="future", demand_time=pd.Timestamp("2021-02-28")
        )
        after = ml.build_features(
            pd.concat([walks, future_walk], ignore_index=True),
            pd.concat([demands, future_bid], ignore_index=True),
            walkers,
            cutoff,
        )
        pd.testing.assert_frame_equal(before, after)

    def test_a_post_cutoff_walk_cannot_settle_a_pre_cutoff_bid(self, toy):
        """The bid_win_rate path, which the blunt test above cannot reach.

        Appending an arbitrary future walk does not exercise the won-pair join:
        it has to be a walk that *resolves a bid the walker had not yet won*.
        Winning a bid after the cutoff is direct evidence the walker was active
        inside the label window, so it must not reach the feature frame.
        """
        walkers, walks, demands = toy
        cutoff = dt.datetime(2021, 2, 21)

        # A bid placed before the cutoff that is still unresolved at the cutoff.
        demands = pd.concat(
            [demands, pd.DataFrame({"order_id": ["oPending"], "walker_id": ["active"],
                                    "demand_time": [pd.Timestamp("2021-02-19")]})],
            ignore_index=True,
        )
        before = ml.build_features(walks, demands, walkers, cutoff)

        # The walk that settles it lands after the cutoff.
        settles = walks.iloc[[0]].assign(
            walk_id="settles", walking_id="oPending",
            checkin_time=pd.Timestamp("2021-02-28"), walk_date=pd.Timestamp("2021-02-28"),
        )
        after = ml.build_features(
            pd.concat([walks, settles], ignore_index=True), demands, walkers, cutoff
        )
        pd.testing.assert_frame_equal(before, after)

    def test_recency_is_measured_from_the_cutoff_not_today(self, toy):
        walkers, walks, demands = toy
        cutoff = dt.datetime(2021, 2, 21)
        features = ml.build_features(walks, demands, walkers, cutoff)

        # Last activity before the cutoff is the 2021-02-20 08:00 walk, i.e. 16
        # hours earlier, which floors to 0 whole days.
        assert features.loc["active", "recency_days"] == 0

        # Measured from cfg.TODAY (2021-02-26) instead it would be ~5 days, so
        # this pins that the cutoff -- not TODAY -- is the reference point.
        assert features.loc["active", "recency_days"] < 5

    def test_eligibility_excludes_long_dormant_walkers(self, toy):
        _, walks, demands = toy
        population = ml.eligible_population(walks, demands, dt.datetime(2021, 2, 25))
        assert "active" in population
        assert "lapsed" not in population, "last active a year before the cutoff"

    def test_dataset_features_and_label_share_an_index(self, toy):
        walkers, walks, demands = toy
        X, y = ml.build_dataset(walks, demands, walkers, dt.datetime(2021, 2, 25))
        assert X.index.equals(y.index)

    def test_no_feature_is_named_like_the_label(self, toy):
        walkers, walks, demands = toy
        X, _ = ml.build_dataset(walks, demands, walkers, dt.datetime(2021, 2, 25))
        assert "activityTag" not in X.columns
        assert "went_passive" not in X.columns


class TestConfigCoherence:
    def test_ml_cutoff_leaves_a_full_label_window(self):
        assert cfg.TODAY - cfg.ML_CUTOFF == dt.timedelta(days=cfg.ACTIVITY_WINDOW_DAYS)

    def test_cohort_thresholds_are_ordered(self):
        assert cfg.COHORT_PASSIVE_MIN_DAYS < cfg.COHORT_LOST_MIN_DAYS
