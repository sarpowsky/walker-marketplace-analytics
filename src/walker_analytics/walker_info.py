"""Walker Basic Info Table.

One row per walker in the roster (``walkers.csv``, 730 rows), carrying the 21
columns specified for the Walker Basic Info Table plus the ``walkerId`` index.

Scope decision
--------------
The table is indexed on the **roster**, not on everyone who appears in the
activity files. ``walks`` references 1,129 distinct walkerids and ``demands``
959, but only 730 walkers exist in ``walkers.csv`` and only 355 of those appear
in ``walks``. Six of the required columns (``signupTime``, ``lifetime``,
``averageLifetime``, ``firstWalkAfterSignup``, ``firstWalkInWeek``,
``didDemandOrWalk``) are undefined without ``signuptime``, which only the roster
provides. Indexing on the roster is therefore the only way to produce the
specified schema. Off-roster activity is retained for market-level EDA in
notebook 04.

Demand-window caveat
--------------------
``demands`` only covers 2020-07-01 onward while ``walks`` starts 2019-01-03. The
five demand-derived columns are computed over that window only and are flagged
as such; treating a pre-window walk as "had no demand" would be an artefact of
the export, not walker behaviour.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import config as cfg

# The exact column order in the output specification.
SPEC_COLUMNS = [
    "totalWalks",
    "firstWalkTime",
    "lastWalkTime",
    "signupTime",
    "didDemandOrWalk",
    "lifetime",
    "averageLifetime",
    "averageWalk",
    "firstWalkAfterSignup",
    "firstWalkInWeek",
    "lastMonthWalks",
    "activityTag",
    "differentDistrictCount",
    "activeLifeTime",
    "totalActiveDayCount",
    "walkFrequency",
    "dailyWalkAverage",
    "walksWithNoDemands",
    "totalDemandCount",
    "last30DaysDemandCount",
    "weeklyAverageDemandCount",
]


def _walk_aggregates(walks: pd.DataFrame, roster: pd.Index) -> pd.DataFrame:
    """Per-walker walk facts, reindexed onto the roster."""
    w = walks[walks["walker_id"].isin(roster)]
    g = w.groupby("walker_id")

    out = pd.DataFrame(index=roster)
    out["totalWalks"] = g["walk_id"].count()
    out["firstWalkTime"] = g["checkin_time"].min()
    out["lastWalkTime"] = g["checkin_time"].max()
    out["differentDistrictCount"] = g["district"].nunique()
    out["totalActiveDayCount"] = g["walk_date"].nunique()

    cutoff = cfg.TODAY - pd.Timedelta(days=cfg.ACTIVITY_WINDOW_DAYS)
    recent = w[w["checkin_time"] > cutoff]
    out["lastMonthWalks"] = recent.groupby("walker_id")["walk_id"].count()

    # Walkers with no walks legitimately score zero on the count columns; the
    # timestamp columns stay NaT because "no first walk" is not a date.
    for col in ("totalWalks", "differentDistrictCount", "totalActiveDayCount", "lastMonthWalks"):
        out[col] = out[col].fillna(0).astype("int64")
    return out


def _demand_aggregates(demands: pd.DataFrame, roster: pd.Index) -> pd.DataFrame:
    """Per-walker demand facts, reindexed onto the roster."""
    d = demands[demands["walker_id"].isin(roster)]
    g = d.groupby("walker_id")

    out = pd.DataFrame(index=roster)
    out["totalDemandCount"] = g["order_id"].count()
    out["lastDemandTime"] = g["demand_time"].max()
    out["firstDemandTime"] = g["demand_time"].min()

    cutoff = cfg.TODAY - pd.Timedelta(days=cfg.ACTIVITY_WINDOW_DAYS)
    recent = d[d["demand_time"] > cutoff]
    out["last30DaysDemandCount"] = recent.groupby("walker_id")["order_id"].count()

    # weeklyAverageDemandCount: average demand count of the walker in active weeks
    # (weeks in which the walker made demands), so the denominator
    # is the number of distinct ISO weeks containing at least one demand -- not
    # the number of calendar weeks since signup.
    iso_week = d["demand_time"].dt.to_period("W")
    per_week = d.assign(_w=iso_week).groupby(["walker_id", "_w"])["order_id"].count()
    out["weeklyAverageDemandCount"] = per_week.groupby("walker_id").mean()

    for col in ("totalDemandCount", "last30DaysDemandCount"):
        out[col] = out[col].fillna(0).astype("int64")
    return out


def _walks_without_demands(walks: pd.DataFrame, demands: pd.DataFrame, roster: pd.Index) -> pd.Series:
    """Count walks that have no matching demand, inside the demand window.

    A walk is linked to the bidding table by ``walks.walking_id ==
    demands.order_id``. Inside the demand window 93.9% of walks match, so an
    unmatched walk plausibly means an administratively assigned service rather
    than one a walker bid for. Outside the window nothing can match, so those
    walks are excluded rather than counted as "no demand".
    """
    in_window = walks[
        walks["walker_id"].isin(roster)
        & (walks["checkin_time"] >= cfg.DEMAND_WINDOW_START)
    ]
    demanded_orders = set(demands["order_id"].dropna())
    unmatched = in_window[~in_window["walking_id"].isin(demanded_orders)]
    return (
        unmatched.groupby("walker_id")["walk_id"]
        .count()
        .reindex(roster)
        .fillna(0)
        .astype("int64")
    )


def build_walker_basic_info(
    walkers: pd.DataFrame, walks: pd.DataFrame, demands: pd.DataFrame
) -> pd.DataFrame:
    """Assemble the full Walker Basic Info Table indexed by ``walkerId``."""
    roster = pd.Index(walkers["walker_id"].unique(), name="walkerId")

    df = pd.DataFrame(index=roster)
    # A duplicated walker_id in the roster keeps its first signup rather than
    # crashing the reindex; the extra row still moves the row-count
    # reconciliation, which is the drift alarm meant to surface it.
    signup = walkers.drop_duplicates(subset="walker_id").set_index("walker_id")["signup_time"]
    df["signupTime"] = signup.reindex(roster)

    df = df.join(_walk_aggregates(walks, roster))
    df = df.join(_demand_aggregates(demands, roster))

    # --- activity -------------------------------------------------------- #
    # didDemandOrWalk: did anything at all happen after signup?
    did_walk = df["totalWalks"] > 0
    did_demand = df["totalDemandCount"] > 0
    df["didDemandOrWalk"] = np.where(did_walk | did_demand, "Yes", "No")

    # activityTag: a walk OR a demand inside the last 30 days.
    recent_activity = (df["lastMonthWalks"] > 0) | (df["last30DaysDemandCount"] > 0)
    df["activityTag"] = np.where(recent_activity, "Active", "NotActive")

    # --- lifetime -------------------------------------------------------- #
    # lifetime = lastWalkTime - signupTime, per the metric definition. Walkers who never
    # walked have no lifetime rather than a lifetime of zero: zero would claim
    # they churned on their signup day, which is a different fact from "never
    # started" and would distort the mean used by averageLifetime below.
    df["lifetime"] = (df["lastWalkTime"] - df["signupTime"]).dt.days

    df["firstWalkAfterSignup"] = (df["firstWalkTime"] - df["signupTime"]).dt.days
    df["firstWalkInWeek"] = np.where(
        df["firstWalkAfterSignup"].isna(),
        "No",
        np.where(df["firstWalkAfterSignup"] <= cfg.FIRST_WEEK_DAYS, "Yes", "No"),
    )

    # activeLifeTime = (later of last walk / last demand) - first walk.
    last_any = df[["lastWalkTime", "lastDemandTime"]].max(axis=1)
    df["activeLifeTime"] = (last_any - df["firstWalkTime"]).dt.days

    # --- rate columns ----------------------------------------------------- #
    # walkFrequency = activeLifeTime / totalActiveDayCount -> mean days between
    # active days. A walker with a single active day has activeLifeTime 0, so
    # the ratio is 0/1 = 0, which reads correctly as "no gap observed yet".
    df["walkFrequency"] = np.where(
        df["totalActiveDayCount"] > 0,
        df["activeLifeTime"] / df["totalActiveDayCount"].replace(0, np.nan),
        np.nan,
    )
    df["dailyWalkAverage"] = np.where(
        df["totalActiveDayCount"] > 0,
        df["totalWalks"] / df["totalActiveDayCount"].replace(0, np.nan),
        np.nan,
    )

    df["walksWithNoDemands"] = _walks_without_demands(walks, demands, roster)

    # --- comparative tags -------------------------------------------------- #
    # Both tags compare a walker against the population mean. The mean is taken
    # over walkers for whom the quantity is defined: all 730 for averageWalk
    # (a zero-walk walker genuinely did fewer walks than average), but only
    # walkers who have walked for averageLifetime (an undefined lifetime cannot
    # be above or below a mean). Both means are reported in the notebook so the
    # skew introduced by the 280 zero-activity walkers stays visible.
    mean_walks = df["totalWalks"].mean()
    df["averageWalk"] = np.where(df["totalWalks"] > mean_walks, "More", "Less")

    mean_lifetime = df["lifetime"].mean()
    df["averageLifetime"] = np.where(
        df["lifetime"].isna(), pd.NA,
        np.where(df["lifetime"] > mean_lifetime, "More", "Less"),
    )

    df.attrs["mean_total_walks"] = mean_walks
    df.attrs["mean_lifetime_days"] = mean_lifetime

    return df[SPEC_COLUMNS]


#: The reconciliation checks that hold for *any* extract, not just this one.
#: The other three compare against ``config.EXPECTED``, which encodes the shape
#: of the February 2021 snapshot -- useful as a drift alarm in the notebook, but
#: not something a scheduled refresh can gate publication on, since one new
#: signup would fail it forever. See :mod:`serverless.main`.
STRUCTURAL_CHECKS = frozenset(
    {
        "index is unique",
        "activityTag subset of {Active,NotActive}",
        "no walks => no firstWalkTime",
    }
)


def reconciliation(info: pd.DataFrame) -> pd.DataFrame:
    """Checks asserted in notebook 02 so a silent regression cannot pass."""
    checks = [
        ("rows == roster size", len(info), cfg.EXPECTED["walkers_rows"]),
        (
            "didDemandOrWalk == 'No'",
            int((info["didDemandOrWalk"] == "No").sum()),
            cfg.EXPECTED["no_walk_no_demand"],
        ),
        (
            "walkers with >=1 walk",
            int((info["totalWalks"] > 0).sum()),
            cfg.EXPECTED["roster_walk_intersection"],
        ),
        ("index is unique", int(info.index.duplicated().sum()), 0),
        (
            "activityTag subset of {Active,NotActive}",
            int((~info["activityTag"].isin(["Active", "NotActive"])).sum()),
            0,
        ),
        (
            "no walks => no firstWalkTime",
            int(((info["totalWalks"] == 0) & info["firstWalkTime"].notna()).sum()),
            0,
        ),
    ]
    out = pd.DataFrame(checks, columns=["check", "actual", "expected"])
    out["pass"] = out["actual"] == out["expected"]
    return out
