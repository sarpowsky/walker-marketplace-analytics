"""Cleaning rules for the three source tables.

Every function here encodes a decision that is defended in
``docs/01-assumptions-and-adjustments.md``. Nothing is dropped silently: each
cleaner either flags a row with a boolean ``*_valid`` column or nulls a single
field, so the audit notebook can always count what was affected.
"""

from __future__ import annotations

import re

import numpy as np
import pandas as pd

from . import config as cfg
from .datetime_utils import parse_mixed

# --------------------------------------------------------------------------- #
# Blank rows
# --------------------------------------------------------------------------- #


def drop_blank_rows(df: pd.DataFrame, key: str) -> pd.DataFrame:
    """Drop rows whose primary key is missing.

    A guard rather than a cleaner: on these three extracts it drops **nothing**,
    and ``.attrs["dropped_blank_rows"]`` records that as 0. The workbooks do
    carry trailing padding rows (269 in walkers, 2 each in walks and demands),
    but those hold only style-bearing, value-less cells, so pandas never
    materialises them -- see the row-count note in :mod:`walker_analytics.config`.

    It stays in the pipeline because a key-less row is not a record, and a CSV
    re-export or a differently-produced extract can surface one. Reporting the
    dropped count keeps that visible instead of silent.
    """
    before = len(df)
    out = df[df[key].notna() & (df[key].astype("string").str.strip() != "")].copy()
    out.attrs["dropped_blank_rows"] = before - len(out)
    return out.reset_index(drop=True)


# --------------------------------------------------------------------------- #
# Categorical normalisation
# --------------------------------------------------------------------------- #

_GENDER_MAP = {
    "male": "Male", "m": "Male",
    "female": "Female", "f": "Female",
    "other": "Other",
}


def normalise_gender(s: pd.Series) -> pd.Series:
    """Collapse ``Male/male/M/m/Female/F/f/Other`` into three categories."""
    return (
        s.astype("string").str.strip().str.lower().map(_GENDER_MAP).astype("string")
    )


# Turkish has two i's: dotted i/İ and dotless ı/I. Python's default casing maps
# i -> I, so "izmir".title() gives "Izmir" while the file elsewhere spells it
# "İzmir" -- two spellings that would never reconcile in a groupby.
_TR_UPPER = str.maketrans("iı", "İI")
_TR_LOWER = str.maketrans("İI", "iı")


def _tr_title_word(word: str) -> str:
    if not word:
        return word
    head = word[0].translate(_TR_UPPER).upper()
    tail = word[1:].translate(_TR_LOWER).lower()
    return head + tail


def _tr_title_value(value: str) -> str:
    return " ".join(_tr_title_word(w) for w in value.split())


def tr_titlecase(s: pd.Series) -> pd.Series:
    """Title-case Turkish place names using Turkish dotted/dotless I rules.

    Applied over the unique values only -- place columns have at most a few
    hundred distinct entries against tens of thousands of rows.
    """
    out = s.astype("string").str.strip()
    uniques = out.dropna().unique()
    mapping = {u: _tr_title_value(u) for u in uniques}
    return out.map(mapping).astype("string")


# --------------------------------------------------------------------------- #
# Place-name harmonisation
# --------------------------------------------------------------------------- #

_TR_FOLD = str.maketrans("şŞıİğĞüÜöÖçÇâÂîÎûÛ", "sSiIgGuUoOcCaAiIuU")


def fold_place(value: str) -> str:
    """ASCII-fold a Turkish place name into a match key.

    ``Kadıköy``, ``Kadikoy`` and ``KADIKÖY`` all fold to ``kadikoy``.
    """
    if value is None or value != value:
        return value
    return str(value).translate(_TR_FOLD).lower().strip()


def build_place_canon(*series: pd.Series) -> dict[str, str]:
    """Choose one canonical spelling per place, across every table at once.

    The files carry the same district under both accented and ASCII-stripped
    spellings -- ``Kadıköy``/``Kadikoy``, ``Beşiktaş``/``Besiktas``,
    ``Kâğıthane``/``Kağıthane``/``Kagithane``. In walks alone this inflates 23
    real districts into 47 apparent ones, so an ungrouped ``value_counts`` splits
    Kadıköy across four spellings and understates the biggest market in the dataset.

    The winner per fold key is the most frequent spelling; ties break toward the
    spelling with more non-ASCII characters, since diacritics are the signal that
    a value was not passed through a lossy ASCII transform. The map is built from
    all three tables together so a district joins to itself across files.
    """
    combined = pd.concat([s.astype("string").dropna() for s in series], ignore_index=True)
    counts = combined.value_counts()

    best: dict[str, tuple[int, int, str]] = {}
    for spelling, freq in counts.items():
        key = fold_place(spelling)
        accents = sum(1 for ch in str(spelling) if ord(ch) > 127)
        candidate = (freq, accents, str(spelling))
        if key not in best or candidate > best[key]:
            best[key] = candidate
    return {key: value[2] for key, value in best.items()}


def apply_place_canon(s: pd.Series, canon: dict[str, str]) -> pd.Series:
    folded = s.astype("string").map(fold_place, na_action="ignore")
    return folded.map(canon, na_action="ignore").astype("string")


def harmonise_places(
    walkers: pd.DataFrame, walks: pd.DataFrame, demands: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Apply one shared district/neighbourhood vocabulary to all three tables."""
    district_canon = build_place_canon(
        walkers["walker_district"], walks["district"], demands["walker_district"]
    )
    hood_canon = build_place_canon(
        walkers["walker_neighborhood"], walks["neighborhood"], demands["walker_neighborhood"]
    )

    walkers = walkers.copy()
    walks = walks.copy()
    demands = demands.copy()

    walkers["walker_district"] = apply_place_canon(walkers["walker_district"], district_canon)
    walks["district"] = apply_place_canon(walks["district"], district_canon)
    demands["walker_district"] = apply_place_canon(demands["walker_district"], district_canon)

    walkers["walker_neighborhood"] = apply_place_canon(walkers["walker_neighborhood"], hood_canon)
    walks["neighborhood"] = apply_place_canon(walks["neighborhood"], hood_canon)
    demands["walker_neighborhood"] = apply_place_canon(demands["walker_neighborhood"], hood_canon)

    return walkers, walks, demands


# --------------------------------------------------------------------------- #
# Tuple-encoded columns
# --------------------------------------------------------------------------- #

_TUPLE_RE = re.compile(r"^\(\s*(-?[\d.eE+-]+)\s*,\s*(-?[\d.eE+-]+)\s*\)$")


def split_rating_tuple(s: pd.Series, prefix: str) -> pd.DataFrame:
    """Split ``"(4.5, 12)"`` into a mean and a response count.

    Critical semantics: ``(0.0, 0)`` means *never rated*, not *rated zero*. The
    mean is therefore set to NaN wherever the count is zero, so that unrated
    walkers are not treated as terrible walkers by any downstream average or
    model. 9,615 of 22,802 demand rows are in this state.
    """
    extracted = s.astype("string").str.extract(_TUPLE_RE)
    mean = pd.to_numeric(extracted[0], errors="coerce")
    count = pd.to_numeric(extracted[1], errors="coerce")
    mean = mean.where(count.fillna(0) > 0, np.nan)
    return pd.DataFrame(
        {f"{prefix}_mean": mean, f"{prefix}_count": count.astype("Float64")}
    )


def split_geo(s: pd.Series) -> pd.DataFrame:
    """Split ``"(41.0, 29.0)"`` into latitude/longitude, nulling bad fixes.

    15 rows read ``(6e-05, 4e-05)`` -- a GPS null island at (0, 0). Anything
    outside the Istanbul bounding box is treated as a failed fix.
    """
    extracted = s.astype("string").str.extract(_TUPLE_RE)
    lat = pd.to_numeric(extracted[0], errors="coerce")
    lon = pd.to_numeric(extracted[1], errors="coerce")
    in_box = (
        lat.between(*cfg.LAT_BOUNDS) & lon.between(*cfg.LON_BOUNDS)
    )
    return pd.DataFrame({"lat": lat.where(in_box), "lon": lon.where(in_box)})


# --------------------------------------------------------------------------- #
# Table-level cleaners
# --------------------------------------------------------------------------- #


def clean_walkers(raw: pd.DataFrame) -> pd.DataFrame:
    df = drop_blank_rows(raw, "walker_id")
    df["gender"] = normalise_gender(df["gender"])
    df["signup_time"] = parse_mixed(df["signuptime"])
    df["walker_province"] = tr_titlecase(df["walker_province"])
    df["walker_district"] = tr_titlecase(df["walker_district"])
    df["walker_neighborhood"] = tr_titlecase(df["walker_neighborhood"])
    return df.drop(columns=["signuptime"])


def clean_walks(raw: pd.DataFrame) -> pd.DataFrame:
    """Clean walks and derive a trustworthy duration.

    The supplied ``duration`` column is the constant 45.0 on all 18,329 rows, so
    it carries no information despite the schema describing it as
    ``endtime - starttime``. It is kept as ``duration_reported`` for the audit
    and superseded by ``duration_minutes`` derived from the timestamps.
    """
    df = drop_blank_rows(raw, "walk_id")

    df["checkin_time"] = parse_mixed(df["checkin_time"])
    df["end_time"] = parse_mixed(df["end_time"])
    df["duration_reported"] = pd.to_numeric(df["duration"], errors="coerce")
    df = df.drop(columns=["duration"])

    df["duration_minutes_raw"] = (
        df["end_time"] - df["checkin_time"]
    ).dt.total_seconds() / 60.0

    # `checkin_time` is documented as the time the walk was *supposed* to start,
    # so it is a schedule field, not an observation. That is why the derived gap
    # runs negative on 1,345 rows (walker started early) and to multiple days on
    # others. Out-of-range values are nulled, never clipped: clipping would
    # invent a 240-minute walk out of a 525,637-minute data error.
    valid = df["duration_minutes_raw"].between(
        cfg.DURATION_MIN_MINUTES, cfg.DURATION_MAX_MINUTES
    )
    df["duration_minutes"] = df["duration_minutes_raw"].where(valid)
    df["duration_valid"] = valid

    dist = pd.to_numeric(df["distance"], errors="coerce")
    dist_valid = dist.between(cfg.DISTANCE_MIN_KM, cfg.DISTANCE_MAX_KM)
    df["distance_km"] = dist.where(dist_valid)
    df["distance_valid"] = dist_valid
    df = df.drop(columns=["distance"])

    df["district"] = tr_titlecase(df["district"])
    df["neighborhood"] = tr_titlecase(df["neighborhood"])

    df["walk_date"] = df["checkin_time"].dt.normalize()
    df["year_month"] = df["checkin_time"].dt.to_period("M").astype("string")
    return df


def clean_demands(raw: pd.DataFrame) -> pd.DataFrame:
    df = drop_blank_rows(raw, "order_id")

    df["demand_time"] = parse_mixed(df["demand_time"])
    df["finished_service_count"] = pd.to_numeric(
        df["finished_service_count"], errors="coerce"
    )
    df["finished_service_count_by_dog"] = pd.to_numeric(
        df["finished_service_count_by_dog"], errors="coerce"
    )
    # is_preferred is null on 14.1% of rows. A missing flag is read as "not
    # flagged as preferred" rather than dropped, because the 1s are the signal.
    df["is_preferred"] = (
        pd.to_numeric(df["is_preferred"], errors="coerce").fillna(0).astype(int)
    )

    df = pd.concat(
        [
            df,
            split_rating_tuple(df["walker_rate_response"], "walker_rating"),
            split_rating_tuple(df["walker_dog_rate_response"], "walker_dog_rating"),
            split_geo(df["walker_geo"]),
        ],
        axis=1,
    )

    df["walker_district"] = tr_titlecase(df["walker_district"])
    df["walker_neighborhood"] = tr_titlecase(df["walker_neighborhood"])

    df["demand_date"] = df["demand_time"].dt.normalize()
    df["year_month"] = df["demand_time"].dt.to_period("M").astype("string")
    return df


def load_clean_all() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Convenience entry point used by every notebook.

    Cleans each table, then runs the cross-table place harmonisation so that
    district names are directly comparable between walkers, walks and demands.
    """
    from . import io

    walkers = clean_walkers(io.load_walkers_raw())
    walks = clean_walks(io.load_walks_raw())
    demands = clean_demands(io.load_demands_raw())
    return harmonise_places(walkers, walks, demands)
