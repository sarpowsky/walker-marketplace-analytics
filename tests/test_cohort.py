"""Cohort labelling rules.

The sticky-window behaviour is the easiest thing in this project to get subtly
wrong, and a mistake would be invisible in the aggregate table -- the monthly
counts would still sum correctly. Each rule and each boundary is pinned here.
"""

from __future__ import annotations

import pandas as pd
import pytest

from walker_analytics import cohort
from walker_analytics.cohort import FIRST, RETAINED, RETURN_LOST, RETURN_PASSIVE


def times(*dates: str) -> pd.Series:
    return pd.Series(pd.to_datetime(list(dates)))


def label(*dates: str) -> list[str]:
    return cohort.label_walker_services(times(*dates))


class TestFirstService:
    def test_single_service_is_first(self):
        assert label("2020-01-01") == [FIRST]

    def test_everything_inside_30_days_is_first(self):
        assert label("2020-01-01", "2020-01-15", "2020-01-31") == [FIRST] * 3

    def test_day_30_is_still_first(self):
        """The window is inclusive: 'his/her first 30 days after the first walk'."""
        assert label("2020-01-01", "2020-01-31")[1] == FIRST

    def test_day_31_leaves_the_first_window(self):
        """Day 31 exits the First window and is judged on its gap instead.

        The gap is also 31 days, so it lands in the 30-60 band -- a walker whose
        second ever service is 31 days after their first is genuinely returning
        from a passive month.
        """
        assert label("2020-01-01", "2020-02-01")[1] == RETURN_PASSIVE


class TestRetained:
    def test_gap_under_30_days_is_retained(self):
        # 2nd service sits inside the first-30-day window; the 3rd is 21 days later.
        assert label("2020-01-01", "2020-01-20", "2020-02-10")[2] == RETAINED

    def test_gap_of_28_days_is_still_retained(self):
        labels = label("2020-01-01", "2020-01-20", "2020-02-10", "2020-03-09")
        assert labels[3] == RETAINED


class TestReturnFromPassive:
    def test_gap_of_30_days_is_passive(self):
        """Boundary: the gap convention is 30-60 days, so 30 is passive."""
        labels = label("2020-01-01", "2020-02-05", "2020-03-06")
        assert labels[2] == RETURN_PASSIVE

    def test_gap_of_59_days_is_passive(self):
        labels = label("2020-01-01", "2020-02-05", "2020-04-04")
        assert labels[2] == RETURN_PASSIVE


class TestReturnFromLost:
    def test_gap_of_60_days_is_lost(self):
        """Boundary: 'more than 60 days' -- 60 itself is treated as lost."""
        labels = label("2020-01-01", "2020-02-05", "2020-04-05")
        assert labels[2] == RETURN_LOST

    def test_long_gap_is_lost(self):
        labels = label("2020-01-01", "2020-02-05", "2020-08-01")
        assert labels[2] == RETURN_LOST


class TestStickiness:
    def test_short_gap_after_a_return_inherits_the_label(self):
        """The rule a vectorised gap comparison would break on."""
        labels = label("2020-01-01", "2020-02-05", "2020-08-01", "2020-08-04")
        assert labels[2] == RETURN_LOST
        assert labels[3] == RETURN_LOST, "3-day gap inside the sticky month must inherit"

    def test_passive_label_is_also_sticky(self):
        labels = label("2020-01-01", "2020-02-05", "2020-03-20", "2020-03-25")
        assert labels[2] == RETURN_PASSIVE
        assert labels[3] == RETURN_PASSIVE

    def test_stickiness_expires_after_30_days(self):
        labels = label("2020-01-01", "2020-02-05", "2020-08-01", "2020-08-20", "2020-09-05")
        assert labels[2] == RETURN_LOST
        assert labels[3] == RETURN_LOST, "within the sticky month"
        assert labels[4] == RETAINED, "35 days after the return -- window expired"

    def test_a_new_return_restarts_the_sticky_window(self):
        labels = label("2020-01-01", "2020-02-05", "2020-03-20", "2020-06-20")
        assert labels[2] == RETURN_PASSIVE, "44-day gap"
        assert labels[3] == RETURN_LOST, "a fresh 92-day gap overrides the old sticky label"

    def test_lost_then_passive_downgrade(self):
        labels = label("2020-01-01", "2020-05-01", "2020-06-15")
        assert labels[1] == RETURN_LOST
        assert labels[2] == RETURN_PASSIVE, "45-day gap is its own passive event"


class TestPartition:
    def test_every_service_gets_exactly_one_label(self):
        dates = ["2020-01-01", "2020-01-10", "2020-02-20", "2020-05-01",
                 "2020-05-05", "2020-09-09", "2020-09-30"]
        labels = label(*dates)
        assert len(labels) == len(dates)
        assert all(x in cohort.LABELS for x in labels)

    def test_first_service_window_takes_precedence_over_a_gap(self):
        """A 29-day gap inside the first 30 days is First, not Retained."""
        assert label("2020-01-01", "2020-01-29") == [FIRST, FIRST]


class TestTableAssembly:
    @pytest.fixture
    def walks(self):
        return pd.DataFrame(
            {
                "walk_id": [f"w{i}" for i in range(6)],
                "walker_id": ["a", "a", "a", "b", "b", "c"],
                "checkin_time": pd.to_datetime(
                    ["2020-01-01", "2020-01-10", "2020-04-01",
                     "2020-02-01", "2020-02-20", "2020-03-15"]
                ),
            }
        )

    def test_labels_align_with_original_rows(self, walks):
        labelled = cohort.label_services(walks)
        assert len(labelled) == len(walks)
        assert set(labelled["walk_id"]) == set(walks["walk_id"])

    def test_each_walker_gets_a_first_service(self, walks):
        labelled = cohort.label_services(walks)
        firsts = labelled[labelled["cohortLabel"] == FIRST]
        assert firsts["walker_id"].nunique() == walks["walker_id"].nunique()

    def test_pivot_preserves_the_total(self, walks):
        table = cohort.build_cohort_table(walks)
        assert table["Total Services"].sum() == len(walks)

    def test_unsorted_input_is_handled(self, walks):
        """Row order in the source file must not change any label."""
        expected = cohort.label_services(walks).set_index("walk_id")["cohortLabel"]
        shuffled = walks.sample(frac=1.0, random_state=7)
        actual = cohort.label_services(shuffled).set_index("walk_id")["cohortLabel"]
        pd.testing.assert_series_equal(expected.sort_index(), actual.sort_index())
