"""Walker Basic Cohort Table.

Every completed walk service is labelled from the *walker's* point of view, then
counts are pivoted by ``yearMonth``.

Rules as specified
------------------
``First Service``
    The walker's first service, plus everything in the 30 days after it.
``Return From Lost``
    The gap since the previous completed service exceeded 60 days. Once a
    service earns this label, every service in the following month inherits it.
``Return From Passive``
    The gap since the previous completed service was 30-60 days. Same one-month
    stickiness.
``Retained``
    The walker also completed a service within 30 days, and none of the above
    applies.

Why a state machine
-------------------
The two "return" rules are *sticky*: the label of a service depends on a label
assigned to an earlier service, not on any property of the service itself. That
is a sequential dependency, so it cannot be expressed as a vectorised gap
comparison -- a walker who returns after 70 days and then walks again 3 days
later must inherit ``Return From Lost``, even though its own gap is 3 days.
Each walker's services are therefore replayed in chronological order.

Ambiguity resolved
------------------
The specification defines the first three labels by explicit conditions and ``Retained``
as "completed a service in 30 days and not labelled as other tags above". Read
literally, ``Retained`` would depend on a *future* service. It is instead read as
a backward-looking gap of under 30 days from the previous service, which is what
makes the four labels a partition of every service after the first. This keeps
every walk labelled exactly once -- asserted in :func:`reconciliation`.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import config as cfg

FIRST = "First Service"
RETAINED = "Retained Service"
RETURN_LOST = "Return From Lost"
RETURN_PASSIVE = "Return From Passive"

LABELS = [FIRST, RETAINED, RETURN_LOST, RETURN_PASSIVE]

# Column names as written in the output specification.
OUTPUT_COLUMNS = {
    FIRST: "First Service Count",
    RETAINED: "Retained Service Count",
    RETURN_LOST: "Return From Lost Count",
    RETURN_PASSIVE: "Return From Passive Count",
}


def label_walker_services(times: pd.Series) -> list[str]:
    """Label one walker's chronologically sorted service timestamps.

    Parameters
    ----------
    times
        Ascending service timestamps for a single walker.

    Returns
    -------
    A label per timestamp, in the same order.
    """
    labels: list[str] = []
    first_time = times.iloc[0]
    previous_time = None

    # When a return label fires it stays in force until this moment passes.
    sticky_label: str | None = None
    sticky_until: pd.Timestamp | None = None

    for current in times:
        # 1. First Service wins outright: the first service and its 30-day tail.
        if (current - first_time).days <= cfg.COHORT_FIRST_DAYS:
            labels.append(FIRST)
            previous_time = current
            continue

        gap_days = (current - previous_time).days

        # 2. A fresh return event overrides and restarts any sticky window.
        if gap_days >= cfg.COHORT_LOST_MIN_DAYS:
            sticky_label = RETURN_LOST
            sticky_until = current + pd.Timedelta(days=cfg.COHORT_STICKY_DAYS)
            labels.append(RETURN_LOST)
        elif gap_days >= cfg.COHORT_PASSIVE_MIN_DAYS:
            sticky_label = RETURN_PASSIVE
            sticky_until = current + pd.Timedelta(days=cfg.COHORT_STICKY_DAYS)
            labels.append(RETURN_PASSIVE)
        # 3. Otherwise inherit an active sticky label...
        elif sticky_until is not None and current <= sticky_until:
            labels.append(sticky_label)
        # 4. ...or fall through to Retained.
        else:
            sticky_label = None
            sticky_until = None
            labels.append(RETAINED)

        previous_time = current

    return labels


def label_services(walks: pd.DataFrame, time_col: str = "checkin_time") -> pd.DataFrame:
    """Attach a cohort label to every walk in the table."""
    df = walks[["walk_id", "walker_id", time_col]].dropna(subset=[time_col]).copy()
    df = df.sort_values(["walker_id", time_col], kind="mergesort")

    labels = np.empty(len(df), dtype=object)
    position = 0
    for _, group in df.groupby("walker_id", sort=False):
        group_labels = label_walker_services(group[time_col])
        labels[position : position + len(group_labels)] = group_labels
        position += len(group_labels)

    df["cohortLabel"] = labels
    df["yearMonth"] = df[time_col].dt.to_period("M").astype("string")
    return df


def build_cohort_table(walks: pd.DataFrame, time_col: str = "checkin_time") -> pd.DataFrame:
    """Monthly counts of each cohort label, indexed by ``yearMonth``."""
    labelled = label_services(walks, time_col=time_col)

    table = (
        labelled.pivot_table(
            index="yearMonth",
            columns="cohortLabel",
            values="walk_id",
            aggfunc="count",
            fill_value=0,
        )
        .reindex(columns=LABELS, fill_value=0)
        .rename(columns=OUTPUT_COLUMNS)
        .sort_index()
    )
    table.columns.name = None
    table["Total Services"] = table.sum(axis=1)
    return table


def reconciliation(
    walks: pd.DataFrame,
    labelled: pd.DataFrame,
    table: pd.DataFrame,
    time_col: str = "checkin_time",
) -> pd.DataFrame:
    """Every walk labelled exactly once, and the pivot preserving the total.

    ``time_col`` must match the column the labelling ran on, or the counts
    compared here are not the counts that were labelled.
    """
    n_walks = int(walks[time_col].notna().sum())
    checks = [
        ("every walk labelled", len(labelled), n_walks),
        ("no null labels", int(labelled["cohortLabel"].isna().sum()), 0),
        (
            "labels within spec",
            int((~labelled["cohortLabel"].isin(LABELS)).sum()),
            0,
        ),
        ("pivot total == walks", int(table["Total Services"].sum()), n_walks),
        (
            "one First Service block per walker",
            int(
                labelled[labelled["cohortLabel"] == FIRST]["walker_id"].nunique()
            ),
            int(labelled["walker_id"].nunique()),
        ),
    ]
    out = pd.DataFrame(checks, columns=["check", "actual", "expected"])
    out["pass"] = out["actual"] == out["expected"]
    return out
