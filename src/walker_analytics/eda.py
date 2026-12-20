"""Analysis helpers for the Walker Service Behaviour section.

The demands table is a **bidding log**, not an order log: a walker browses the
pool of open orders filtered by district and submits a match request, so one
``order_id`` can carry many competing rows (up to 277 here). Nearly every
function below exists to exploit that structure, because it turns the dataset
into a two-sided marketplace-liquidity problem rather than a plain activity log.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import config as cfg


# --------------------------------------------------------------------------- #
# Linking bids to outcomes
# --------------------------------------------------------------------------- #


def won_pair_set(walks: pd.DataFrame) -> set[tuple]:
    """The (order, walker) pairs that constitute a won bid.

    This is the single definition of a *won* bid in the project. ``ml`` builds
    it from cutoff-limited walks for the leakage-controlled features; keeping
    the semantics here means the two can never silently diverge.
    """
    return set(
        map(
            tuple,
            walks[["walking_id", "walker_id"]].dropna().drop_duplicates().to_numpy(),
        )
    )


def attach_bid_outcomes(demands: pd.DataFrame, walks: pd.DataFrame) -> pd.DataFrame:
    """Mark each bid as won / lost and record how contested its order was.

    A bid is **won** when the same walker later performed a walk under the same
    order (``walks.walking_id == demands.order_id`` *and* the walker ids match).
    Matching on the order alone would only say the order was filled by somebody,
    which conflates market fill rate with individual success.
    """
    won_pairs = won_pair_set(walks)
    filled_orders = set(walks["walking_id"].dropna())

    out = demands.copy()
    out["won"] = [
        (order, walker) in won_pairs
        for order, walker in zip(out["order_id"], out["walker_id"])
    ]
    out["order_filled"] = out["order_id"].isin(filled_orders)
    out["n_bids_on_order"] = out.groupby("order_id")["order_id"].transform("size")
    out["is_rated"] = out["walker_rating_count"].fillna(0) > 0
    return out


def win_rate_by(bids: pd.DataFrame, by, label: str = "segment") -> pd.DataFrame:
    """Bid count and win rate grouped by any column or binning."""
    grouped = bids.groupby(by, observed=True)["won"]
    out = grouped.agg(bids="size", wins="sum")
    out["win_rate"] = out["wins"] / out["bids"]
    out.index.name = label
    return out


# Reusable bins so every win-rate table in the notebook cuts the same way.
RATING_BINS = ([-1, 0, 5, 20, 50, np.inf], ["0 (unrated)", "1-5", "6-20", "21-50", "50+"])
EXPERIENCE_BINS = ([-1, 0, 5, 20, 100, np.inf], ["0", "1-5", "6-20", "21-100", "100+"])
COMPETITION_BINS = ([0, 1, 2, 4, 9, np.inf], ["1", "2", "3-4", "5-9", "10+"])


def binned(series: pd.Series, spec) -> pd.Series:
    edges, labels = spec
    return pd.cut(series, edges, labels=labels)


# --------------------------------------------------------------------------- #
# Market liquidity
# --------------------------------------------------------------------------- #


def order_liquidity(bids: pd.DataFrame) -> pd.DataFrame:
    """Per-order bid depth and whether the order was ultimately served."""
    return bids.groupby("order_id").agg(
        n_bids=("walker_id", "size"),
        n_walkers=("walker_id", "nunique"),
        filled=("order_filled", "first"),
        district=("walker_district", "first"),
        service_type=("service_type", "first"),
        demand_time=("demand_time", "min"),
    )


def fill_rate_by_depth(orders: pd.DataFrame) -> pd.DataFrame:
    """Does more competing supply make an order more likely to be served?

    The absolute fill rate is understated -- walks and demands are independent
    samples of the platform, so an order's walk is not guaranteed to be in the
    walks extract. The **gradient** across depth buckets is the trustworthy
    signal, since that sampling gap applies evenly to every bucket.
    """
    depth = binned(orders["n_bids"], COMPETITION_BINS)
    out = orders.groupby(depth, observed=True).agg(
        orders=("filled", "size"), fill_rate=("filled", "mean")
    )
    out.index.name = "bids on order"
    return out


def district_balance(walks: pd.DataFrame, bids: pd.DataFrame, min_walks: int = 50) -> pd.DataFrame:
    """Supply/demand balance per district.

    ``bids_per_walk`` is the crowding ratio: how many walker bids the market
    generates for each completed walk in that district. High values mean walkers
    are competing hard for scarce orders; low values mean orders may be going
    unserved for lack of supply.
    """
    walk_counts = walks.groupby("district").size().rename("walks")
    bid_counts = bids.groupby("walker_district").size().rename("bids")
    walkers = bids.groupby("walker_district")["walker_id"].nunique().rename("active_walkers")

    out = pd.concat([walk_counts, bid_counts, walkers], axis=1).fillna(0)
    out = out[out["walks"] >= min_walks].copy()
    out["bids_per_walk"] = out["bids"] / out["walks"].replace(0, np.nan)
    out["walks_per_walker"] = out["walks"] / out["active_walkers"].replace(0, np.nan)
    return out.sort_values("walks", ascending=False)


# --------------------------------------------------------------------------- #
# Time series
# --------------------------------------------------------------------------- #


def monthly_activity(walks: pd.DataFrame, demands: pd.DataFrame) -> pd.DataFrame:
    """Walks, demands and active walkers per calendar month."""
    walk_m = walks.groupby("year_month").agg(
        walks=("walk_id", "size"), active_walkers=("walker_id", "nunique")
    )
    demand_m = demands.groupby("year_month").agg(
        demands=("order_id", "size"), bidding_walkers=("walker_id", "nunique")
    )
    return walk_m.join(demand_m, how="outer").sort_index()


def hour_of_day(walks: pd.DataFrame) -> pd.Series:
    return walks["checkin_time"].dt.hour.value_counts().sort_index()


def day_of_week(walks: pd.DataFrame) -> pd.Series:
    order = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    counts = walks["checkin_time"].dt.day_name().str[:3].value_counts()
    return counts.reindex(order)


# --------------------------------------------------------------------------- #
# Cold start
# --------------------------------------------------------------------------- #


def cold_start_curve(bids: pd.DataFrame, max_bids: int = 30) -> pd.DataFrame:
    """Win rate against a walker's cumulative bid number.

    Ordering each walker's bids chronologically and asking "what fraction of
    first bids won, of second bids, ..." isolates the experience effect from
    the composition effect of heavy bidders dominating the pooled average.
    """
    ordered = bids.sort_values(["walker_id", "demand_time"]).copy()
    ordered["bid_number"] = ordered.groupby("walker_id").cumcount() + 1
    subset = ordered[ordered["bid_number"] <= max_bids]
    out = subset.groupby("bid_number")["won"].agg(bids="size", win_rate="mean")
    return out


def survival_after_losing_streak(bids: pd.DataFrame) -> pd.DataFrame:
    """Do walkers who never win stop bidding sooner than walkers who do?

    Links the cold-start finding to churn: for each walker, whether they ever
    won a bid, against how long they stayed active in the bidding pool.
    """
    per_walker = bids.groupby("walker_id").agg(
        bids=("won", "size"),
        wins=("won", "sum"),
        first_bid=("demand_time", "min"),
        last_bid=("demand_time", "max"),
    )
    per_walker["ever_won"] = per_walker["wins"] > 0
    per_walker["bidding_span_days"] = (
        per_walker["last_bid"] - per_walker["first_bid"]
    ).dt.days
    per_walker["days_since_last_bid"] = (
        cfg.TODAY - per_walker["last_bid"]
    ).dt.days
    per_walker["still_active"] = (
        per_walker["days_since_last_bid"] <= cfg.ACTIVITY_WINDOW_DAYS
    )
    return per_walker


def summarise_cold_start(per_walker: pd.DataFrame) -> pd.DataFrame:
    out = per_walker.groupby("ever_won").agg(
        walkers=("bids", "size"),
        median_bids=("bids", "median"),
        median_span_days=("bidding_span_days", "median"),
        still_active_rate=("still_active", "mean"),
    )
    out.index = out.index.map({False: "never won a bid", True: "won at least once"})
    return out
