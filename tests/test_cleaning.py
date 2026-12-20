"""Cleaning rules and the multi-format timestamp parser."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from walker_analytics import cleaning, datetime_utils


class TestDatetimeParsing:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("2019-11-03 22:01:38", "2019-11-03 22:01:38"),
            ("2019-11-06 9:47:59", "2019-11-06 09:47:59"),   # single-digit hour
            ("2020-10-12T11:38:52", "2020-10-12 11:38:52"),  # T separator
            ("2020/10/12T11:38:52", "2020-10-12 11:38:52"),  # slash date
            ("2020/10/12 11:38:52", "2020-10-12 11:38:52"),
            ("2020.10.12T11:38:52", "2020-10-12 11:38:52"),  # dot date
            ("20201012T11:38:52", "2020-10-12 11:38:52"),    # compact date
            ("20201012T9:38:52", "2020-10-12 09:38:52"),
        ],
    )
    def test_every_observed_format_parses(self, raw, expected):
        result = datetime_utils.parse_mixed(pd.Series([raw]))
        assert result.iloc[0] == pd.Timestamp(expected)

    def test_day_and_month_are_not_transposed(self):
        """A date past the 12th proves the parser is not reading US order."""
        result = datetime_utils.parse_mixed(pd.Series(["2020-03-25 10:00:00"]))
        assert result.iloc[0].month == 3 and result.iloc[0].day == 25

    def test_unparseable_becomes_nat_not_an_exception(self):
        result = datetime_utils.parse_mixed(pd.Series(["not a date", None]))
        assert result.isna().all()

    def test_parse_report_flags_only_real_failures(self):
        raw = pd.Series(["2020-01-01 00:00:00", "garbage", None])
        parsed = datetime_utils.parse_mixed(raw)
        report = datetime_utils.parse_report(raw, parsed)
        assert len(report) == 1 and report["raw"].iloc[0] == "garbage"


class TestGender:
    def test_casing_and_abbreviations_collapse(self):
        raw = pd.Series(["Male", "male", "M", "m", "Female", "F", "f", "Other"])
        out = cleaning.normalise_gender(raw)
        assert out.tolist() == ["Male"] * 4 + ["Female"] * 3 + ["Other"]

    def test_unknown_value_becomes_na(self):
        assert cleaning.normalise_gender(pd.Series(["???"])).isna().all()


class TestTurkishCasing:
    def test_dotless_i_is_capitalised_correctly(self):
        """Python's default .title() would give 'Izmir', which never matches 'İzmir'."""
        assert cleaning.tr_titlecase(pd.Series(["izmir"])).iloc[0] == "İzmir"

    def test_existing_dotted_capital_is_preserved(self):
        assert cleaning.tr_titlecase(pd.Series(["İstanbul"])).iloc[0] == "İstanbul"

    def test_multiword_names(self):
        assert cleaning.tr_titlecase(pd.Series(["sahrayı cedit"])).iloc[0] == "Sahrayı Cedit"


class TestPlaceHarmonisation:
    def test_accented_and_folded_spellings_fold_together(self):
        assert cleaning.fold_place("Kadıköy") == cleaning.fold_place("Kadikoy")
        assert cleaning.fold_place("Beşiktaş") == cleaning.fold_place("Besiktas")
        assert cleaning.fold_place("Kâğıthane") == cleaning.fold_place("Kagithane")

    def test_distinct_districts_do_not_collide(self):
        assert cleaning.fold_place("Kadıköy") != cleaning.fold_place("Maltepe")

    def test_canon_prefers_the_more_frequent_spelling(self):
        series = pd.Series(["Kadıköy"] * 10 + ["Kadikoy"] * 2)
        canon = cleaning.build_place_canon(series)
        assert canon[cleaning.fold_place("Kadikoy")] == "Kadıköy"

    def test_canon_breaks_ties_toward_the_accented_form(self):
        series = pd.Series(["Kadıköy", "Kadikoy"])
        canon = cleaning.build_place_canon(series)
        assert canon[cleaning.fold_place("Kadikoy")] == "Kadıköy"

    def test_applying_canon_merges_variants(self):
        series = pd.Series(["Kadıköy", "Kadikoy", "Beşiktaş"])
        canon = cleaning.build_place_canon(series)
        out = cleaning.apply_place_canon(series, canon)
        assert out.nunique() == 2


class TestRatingTuples:
    def test_values_are_split_into_mean_and_count(self):
        out = cleaning.split_rating_tuple(pd.Series(["(4.5, 12)"]), "r")
        assert out["r_mean"].iloc[0] == 4.5
        assert out["r_count"].iloc[0] == 12

    def test_zero_count_nulls_the_mean(self):
        """(0.0, 0) means unrated, not rated zero -- the dataset's worst trap."""
        out = cleaning.split_rating_tuple(pd.Series(["(0.0, 0)"]), "r")
        assert pd.isna(out["r_mean"].iloc[0])
        assert out["r_count"].iloc[0] == 0

    def test_a_genuine_zero_rating_with_responses_is_kept(self):
        out = cleaning.split_rating_tuple(pd.Series(["(0.0, 3)"]), "r")
        assert out["r_mean"].iloc[0] == 0.0

    def test_unrated_rows_are_excluded_from_the_mean(self):
        raw = pd.Series(["(5.0, 2)", "(0.0, 0)", "(4.0, 1)"])
        out = cleaning.split_rating_tuple(raw, "r")
        assert out["r_mean"].mean() == pytest.approx(4.5)


class TestGeo:
    def test_valid_istanbul_coordinates_survive(self):
        out = cleaning.split_geo(pd.Series(["(41.0, 29.0)"]))
        assert out["lat"].iloc[0] == 41.0 and out["lon"].iloc[0] == 29.0

    def test_null_island_is_rejected(self):
        out = cleaning.split_geo(pd.Series(["(6e-05, 4e-05)"]))
        assert out["lat"].isna().all() and out["lon"].isna().all()

    def test_coordinates_outside_istanbul_are_rejected(self):
        out = cleaning.split_geo(pd.Series(["(52.5, 13.4)"]))  # Berlin
        assert out["lat"].isna().all()


class TestBlankRows:
    def test_rows_without_a_key_are_dropped(self):
        df = pd.DataFrame({"walk_id": ["a", None, "", "b"], "x": [1, 2, 3, 4]})
        out = cleaning.drop_blank_rows(df, "walk_id")
        assert len(out) == 2
        assert out.attrs["dropped_blank_rows"] == 2

    def test_index_is_reset(self):
        df = pd.DataFrame({"walk_id": [None, "a"], "x": [1, 2]})
        out = cleaning.drop_blank_rows(df, "walk_id")
        assert out.index.tolist() == [0]
