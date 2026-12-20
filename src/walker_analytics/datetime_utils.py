"""Datetime parsing for a column that arrives in eight different formats.

The three source files encode timestamps inconsistently. Observed variants:

    2019-11-03 22:01:38     ISO, zero-padded hour      (most rows)
    2019-11-06 9:47:59      ISO, single-digit hour
    2020-10-12T11:38:52     ISO with a T separator
    2020/10/12T11:38:52     slash date, T separator
    2020/10/12 11:38:52     slash date, space separator
    2020.10.12T11:38:52     dot date, T separator
    2020.10.12 11:38:52     dot date, space separator
    20201012T11:38:52       compact date, no separators

Handing these straight to ``pandas.to_datetime(format="mixed")`` is ambiguous:
it infers a format per element, so ``2020/03/04`` could be read day-first or
month-first depending on what the rest of the column looks like. Normalising the
*separators* first collapses every variant to an unambiguous ``YYYY-MM-DD``
ordering, after which per-element inference has only one reading available and
the day/month question cannot arise.
"""

from __future__ import annotations

import pandas as pd

# Ordered: the compact 8-digit form must be caught before separators are stripped.
_ISO_COMPACT = r"^(\d{4})(\d{2})(\d{2})[T ]"


def normalise_timestamp_strings(s: pd.Series) -> pd.Series:
    """Rewrite every observed timestamp variant into ``YYYY-MM-DD HH:MM:SS``."""
    out = s.astype("string").str.strip()

    # 20201012T11:38:52 -> 2020-10-12T11:38:52
    out = out.str.replace(_ISO_COMPACT, r"\1-\2-\3 ", regex=True)

    # Unify date separators: 2020/10/12 and 2020.10.12 -> 2020-10-12
    out = out.str.replace(r"[/.]", "-", regex=True)

    # Unify the date/time separator: T -> space
    out = out.str.replace("T", " ", regex=False)

    # Collapse any doubled whitespace introduced above
    out = out.str.replace(r"\s+", " ", regex=True).str.strip()

    return out


def parse_mixed(s: pd.Series, *, errors: str = "coerce") -> pd.Series:
    """Parse a timestamp column that mixes the eight known formats.

    ``format="mixed"`` still infers per element, but every value reaching it has
    already been rewritten to ``YYYY-MM-DD HH:MM:SS`` by
    :func:`normalise_timestamp_strings`, so the inference is constrained to one
    unambiguous reading and single-digit hours are absorbed for free. Anything
    that still fails becomes ``NaT`` and is reported by :func:`parse_report`.
    """
    normalised = normalise_timestamp_strings(s)
    return pd.to_datetime(normalised, format="mixed", errors=errors)


def parse_report(original: pd.Series, parsed: pd.Series) -> pd.DataFrame:
    """Rows where a non-null input produced ``NaT`` -- i.e. a parser miss."""
    failed = parsed.isna() & original.notna() & (original.astype("string").str.len() > 0)
    return pd.DataFrame({"raw": original[failed]})


def format_signature(s: pd.Series) -> pd.Series:
    """Digit-masked signature of each raw value, for auditing format variety.

    ``2019-11-03 22:01:38`` -> ``9999-99-99 99:99:99``. Counting these is the
    fastest way to prove how many distinct encodings a column really contains.
    """
    return (
        s.astype("string")
        .str.strip()
        .str.replace(r"\d", "9", regex=True)
        .value_counts()
    )
