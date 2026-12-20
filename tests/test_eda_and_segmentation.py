"""Bid-outcome logic and the segmentation pipeline.

The definition of a *won bid* is the single most load-bearing line in notebook
04 -- every win rate, the cold-start curve and the segmentation's `bidWinRate`
all descend from it. It is easy to get subtly wrong in a way that still produces
plausible percentages, so it is pinned here rather than trusted.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from walker_analytics import config as cfg, eda, segmentation as seg


@pytest.fixture
def market():
    """Two orders, three walkers, one order won and one filled by an outsider."""
    demands = pd.DataFrame(
        {
            "order_id": ["o1", "o1", "o2", "o3"],
            "walker_id": ["winner", "loser", "winner", "loser"],
            "demand_time": pd.to_datetime(
                ["2020-08-01", "2020-08-01", "2020-08-05", "2020-09-01"]
            ),
            "walker_district": ["Kadıköy", "Kadıköy", "Kadıköy", "Üsküdar"],
            "service_type": ["Planned", "Planned", "Package", "Planned"],
            "walker_rating_count": [12.0, 0.0, 12.0, 0.0],
        }
    )
    walks = pd.DataFrame(
        {
            "walk_id": ["w1", "w2"],
            "walker_id": ["winner", "outsider"],
            "walking_id": ["o1", "o2"],
            "checkin_time": pd.to_datetime(["2020-08-02", "2020-08-06"]),
            "district": ["Kadıköy", "Kadıköy"],
        }
    )
    return demands, walks


class TestBidOutcomes:
    def test_a_bid_is_won_only_when_the_walker_also_matches(self, market):
        """o2 was filled, but by `outsider` -- `winner`'s bid on it is a loss."""
        demands, walks = market
        out = eda.attach_bid_outcomes(demands, walks)
        won = out.set_index(["order_id", "walker_id"])["won"]
        assert won[("o1", "winner")]
        assert not won[("o1", "loser")], "lost the order to another walker"
        assert not won[("o2", "winner")], "order filled by someone else is not a win"

    def test_order_filled_is_order_level_not_walker_level(self, market):
        """The distinction between market fill rate and individual success."""
        demands, walks = market
        out = eda.attach_bid_outcomes(demands, walks).set_index(["order_id", "walker_id"])
        assert out.loc[("o2", "winner"), "order_filled"], "somebody served it"
        assert not out.loc[("o2", "winner"), "won"], "but not this walker"
        assert not out.loc[("o3", "loser"), "order_filled"], "never served"

    def test_bid_depth_counts_every_row_on_the_order(self, market):
        demands, walks = market
        out = eda.attach_bid_outcomes(demands, walks)
        assert out.loc[out["order_id"] == "o1", "n_bids_on_order"].tolist() == [2, 2]
        assert out.loc[out["order_id"] == "o2", "n_bids_on_order"].tolist() == [1]

    def test_is_rated_treats_a_zero_count_as_unrated(self, market):
        demands, walks = market
        out = eda.attach_bid_outcomes(demands, walks)
        assert out.loc[out["walker_id"] == "winner", "is_rated"].all()
        assert not out.loc[out["walker_id"] == "loser", "is_rated"].any()

    def test_win_rate_by_divides_wins_by_bids(self, market):
        demands, walks = market
        out = eda.win_rate_by(eda.attach_bid_outcomes(demands, walks), "walker_id")
        assert out.loc["winner", "bids"] == 2
        assert out.loc["winner", "wins"] == 1
        assert out.loc["winner", "win_rate"] == pytest.approx(0.5)
        assert out.loc["loser", "win_rate"] == pytest.approx(0.0)


class TestLiquidity:
    def test_fill_rate_is_computed_per_depth_bucket(self, market):
        demands, walks = market
        bids = eda.attach_bid_outcomes(demands, walks)
        out = eda.fill_rate_by_depth(eda.order_liquidity(bids))
        # o2 (filled) and o3 (not) are single-bid; o1 (filled) has two bids.
        assert out.loc["1", "orders"] == 2
        assert out.loc["1", "fill_rate"] == pytest.approx(0.5)
        assert out.loc["2", "fill_rate"] == pytest.approx(1.0)

    def test_district_balance_is_bids_over_walks_not_the_reverse(self, market):
        """A crowding ratio above 1 must mean 'more bids than work'."""
        demands, walks = market
        bids = eda.attach_bid_outcomes(demands, walks)
        out = eda.district_balance(walks, bids, min_walks=1)
        # Kadıköy: 2 walks, 3 bids from 2 distinct walkers.
        assert out.loc["Kadıköy", "walks"] == 2
        assert out.loc["Kadıköy", "bids"] == 3
        assert out.loc["Kadıköy", "bids_per_walk"] == pytest.approx(1.5)
        assert out.loc["Kadıköy", "walks_per_walker"] == pytest.approx(1.0)

    def test_district_balance_drops_thin_districts(self, market):
        demands, walks = market
        bids = eda.attach_bid_outcomes(demands, walks)
        assert "Üsküdar" not in eda.district_balance(walks, bids, min_walks=1).index


class TestColdStart:
    def test_bid_number_restarts_for_each_walker(self, market):
        demands, walks = market
        bids = eda.attach_bid_outcomes(demands, walks)
        out = eda.cold_start_curve(bids)
        assert out.loc[1, "bids"] == 2, "both walkers have a first bid"
        assert out.loc[2, "bids"] == 2, "and both have a second"

    def test_bid_number_follows_time_not_row_order(self):
        bids = pd.DataFrame(
            {
                "walker_id": ["a", "a"],
                "demand_time": pd.to_datetime(["2020-09-01", "2020-08-01"]),
                "won": [True, False],
            }
        )
        out = eda.cold_start_curve(bids)
        assert out.loc[1, "win_rate"] == 0.0, "the August bid is bid number 1"
        assert out.loc[2, "win_rate"] == 1.0

    def test_survival_splits_on_ever_winning(self, market):
        demands, walks = market
        bids = eda.attach_bid_outcomes(demands, walks)
        summary = eda.summarise_cold_start(eda.survival_after_losing_streak(bids))
        assert summary.loc["never won a bid", "walkers"] == 1
        assert summary.loc["won at least once", "walkers"] == 1

    def test_bidding_span_is_last_minus_first(self, market):
        demands, walks = market
        bids = eda.attach_bid_outcomes(demands, walks)
        per = eda.survival_after_losing_streak(bids)
        assert per.loc["winner", "bidding_span_days"] == 4
        assert per.loc["loser", "bidding_span_days"] == 31


@pytest.fixture
def seg_frame():
    """Three tight blobs, so a correct pipeline must recover them at k=3."""
    rng = np.random.default_rng(0)
    blocks = []
    for walks, demands_, recency in ((200, 300, 5), (20, 30, 90), (1, 1, 500)):
        blocks.append(
            pd.DataFrame(
                {
                    "totalWalks": rng.normal(walks, walks * 0.03, 40).clip(0),
                    "activeLifeTime": rng.normal(walks * 2, walks * 0.05, 40).clip(0),
                    "totalActiveDayCount": rng.normal(walks * 0.8, walks * 0.03, 40).clip(0),
                    "dailyWalkAverage": rng.normal(1.2, 0.02, 40),
                    "differentDistrictCount": rng.normal(3, 0.05, 40),
                    "recencyDays": rng.normal(recency, recency * 0.03, 40).clip(0),
                    "totalDemandCount": rng.normal(demands_, demands_ * 0.03, 40).clip(0),
                    "bidWinRate": rng.normal(0.3, 0.005, 40),
                }
            )
        )
    return pd.concat(blocks, ignore_index=True)[seg.FEATURES]


class TestScaling:
    def test_log_is_applied_before_scaling_and_only_to_the_skewed_counts(self, seg_frame):
        matrix, scaler, transformed = seg.scale_features(seg_frame)
        for col in seg.LOG_FEATURES:
            expected = np.log1p(seg_frame[col].clip(lower=0))
            pd.testing.assert_series_equal(transformed[col], expected, check_names=False)
        for col in set(seg.FEATURES) - set(seg.LOG_FEATURES):
            pd.testing.assert_series_equal(transformed[col], seg_frame[col], check_names=False)

    def test_scaling_leaves_every_feature_comparable(self, seg_frame):
        """The whole point: no feature may dominate the distance metric."""
        matrix, _, _ = seg.scale_features(seg_frame)
        assert np.allclose(matrix.mean(axis=0), 0, atol=1e-9)
        assert np.allclose(matrix.std(axis=0), 1, atol=1e-9)

    def test_ordering_matters_scaling_first_would_differ(self, seg_frame):
        """Guards the documented order, which a refactor could silently swap."""
        log_then_scale, _, _ = seg.scale_features(seg_frame)
        scaled = (seg_frame - seg_frame.mean()) / seg_frame.std(ddof=0)
        scale_then_log = scaled.copy()
        for col in seg.LOG_FEATURES:
            scale_then_log[col] = np.log1p(scaled[col].clip(lower=0))
        assert not np.allclose(log_then_scale, scale_then_log.to_numpy())


class TestFeatureFrame:
    def test_non_transacting_walkers_are_excluded(self):
        info = pd.DataFrame(
            {
                "totalWalks": [5, 0],
                "activeLifeTime": [30.0, np.nan],
                "totalActiveDayCount": [4, 0],
                "dailyWalkAverage": [1.25, np.nan],
                "differentDistrictCount": [2, 0],
                "totalDemandCount": [7, 0],
                "lastWalkTime": pd.to_datetime(["2021-02-01", None]),
                "didDemandOrWalk": ["Yes", "No"],
            },
            index=pd.Index(["doer", "ghost"], name="walkerId"),
        )
        bids = pd.DataFrame(
            {
                "walker_id": ["doer"] * 7,
                "won": [True, True, False, False, False, False, False],
                "demand_time": pd.to_datetime(["2021-01-15"] * 7),
            }
        )
        out = seg.build_feature_frame(info, bids)
        assert list(out.index) == ["doer"]
        assert out.loc["doer", "bidWinRate"] == pytest.approx(2 / 7)
        assert out.loc["doer", "recencyDays"] == (cfg.TODAY - pd.Timestamp("2021-02-01")).days
        assert list(out.columns) == seg.FEATURES


class TestPartitionValidation:
    def test_stability_is_chance_corrected_and_near_one_on_clean_blobs(self, seg_frame):
        matrix, _, _ = seg.scale_features(seg_frame)
        result = seg.stability_check(matrix, 3, n_runs=5)
        assert set(result) == {"mean_ari", "min_ari"}
        assert result["min_ari"] > 0.9, "three separated blobs must resurvive resampling"

    def test_stability_falls_when_the_structure_is_absent(self):
        """The metric the old raw-agreement version could not fail."""
        rng = np.random.default_rng(1)
        matrix = rng.normal(size=(120, 8))
        assert seg.stability_check(matrix, 4, n_runs=5)["mean_ari"] < 0.6

    def test_hierarchical_cross_check_recovers_the_same_blobs(self, seg_frame):
        from sklearn.metrics import adjusted_rand_score

        matrix, _, _ = seg.scale_features(seg_frame)
        _, kmeans_labels = seg.fit_kmeans(matrix, 3)
        ward = seg.cross_check_hierarchical(matrix, 3)
        assert adjusted_rand_score(kmeans_labels, ward) == pytest.approx(1.0)

    def test_pca_is_two_components_and_does_not_alter_the_matrix(self, seg_frame):
        matrix, _, _ = seg.scale_features(seg_frame)
        projection, pca = seg.pca_projection(matrix)
        assert projection.shape == (len(seg_frame), 2)
        assert matrix.shape[1] == len(seg.FEATURES), "clustering space is untouched"


class TestProfiles:
    def test_profile_reports_medians_on_the_original_scale(self, seg_frame):
        matrix, _, _ = seg.scale_features(seg_frame)
        _, labels = seg.fit_kmeans(matrix, 3)
        profile = seg.profile_segments(seg_frame, labels)
        assert profile["walkers"].sum() == len(seg_frame)
        assert profile["totalWalks"].max() > 100, "medians are un-logged"
