"""Unsupervised walker segmentation.

This segmentation is deliberately different from the Walker Basic Cohort
section. The cohort table classifies **services** by recency rules; this
module classifies **walkers** by their whole behavioural profile, so a walker
lands in exactly one segment rather than moving between labels month to month.

Features are drawn from the Walker Basic Info Table plus a small number of
bidding-behaviour features derived in notebook 04, because the EDA showed that
bid conversion separates walkers far more sharply than walk counts alone.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.cluster import AgglomerativeClustering, KMeans
from sklearn.decomposition import PCA
from sklearn.metrics import (
    adjusted_rand_score,
    calinski_harabasz_score,
    davies_bouldin_score,
    silhouette_score,
)
from sklearn.preprocessing import StandardScaler

from . import config as cfg

# Chosen in notebook 05 §2, one justification per feature.
FEATURES = [
    "totalWalks",            # volume delivered
    "activeLifeTime",        # tenure actually spent working
    "totalActiveDayCount",   # spread of activity
    "dailyWalkAverage",      # intensity on a working day
    "differentDistrictCount",  # geographic flexibility
    "recencyDays",           # days since last activity -- the churn axis
    "totalDemandCount",      # bidding effort
    "bidWinRate",            # bidding effectiveness
]

# Counts with long right tails; log1p before scaling so a single 300-walk walker
# does not define an entire principal axis.
LOG_FEATURES = [
    "totalWalks",
    "totalActiveDayCount",
    "totalDemandCount",
    "activeLifeTime",
    "recencyDays",
]


def build_feature_frame(info: pd.DataFrame, bids: pd.DataFrame) -> pd.DataFrame:
    """Assemble the segmentation matrix for walkers who did something.

    Walkers who never walked and never bid (280 of the 730) are excluded. They
    are not a behavioural segment to be discovered -- they are a known, already
    quantified group, and including them would guarantee that the first cluster
    the algorithm finds is simply "did nothing", crowding the remaining
    structure into the leftovers.
    """
    per_walker = bids.groupby("walker_id").agg(
        bidsPlaced=("won", "size"), bidsWon=("won", "sum")
    )

    frame = info.join(per_walker)
    frame["bidWinRate"] = (frame["bidsWon"] / frame["bidsPlaced"]).fillna(0.0)

    last_walk = frame["lastWalkTime"]
    last_bid = bids.groupby("walker_id")["demand_time"].max()
    last_any = pd.concat([last_walk, frame.index.to_series().map(last_bid)], axis=1).max(axis=1)
    frame["recencyDays"] = (cfg.TODAY - last_any).dt.days

    active = frame[frame["didDemandOrWalk"] == "Yes"].copy()

    out = active[FEATURES].copy()
    # A walker with activity but no walks has no meaningful walk-shape metrics;
    # zero is the correct reading for counts and rates here.
    out["dailyWalkAverage"] = out["dailyWalkAverage"].fillna(0.0)
    out["activeLifeTime"] = out["activeLifeTime"].fillna(0.0)
    return out


def scale_features(frame: pd.DataFrame) -> tuple[np.ndarray, StandardScaler, pd.DataFrame]:
    """Log-transform the skewed counts, then standardise.

    K-Means minimises squared Euclidean distance, so a feature measured in
    hundreds (``totalDemandCount``) would silently outweigh one measured in
    units (``bidWinRate``) by four orders of magnitude in the objective.
    Standardising is not optional here.
    """
    transformed = frame.copy()
    for col in LOG_FEATURES:
        transformed[col] = np.log1p(transformed[col].clip(lower=0))

    scaler = StandardScaler()
    matrix = scaler.fit_transform(transformed)
    return matrix, scaler, transformed


def evaluate_k(matrix: np.ndarray, k_range=range(2, 9)) -> pd.DataFrame:
    """Inertia plus three internal validity indices for each candidate k.

    The elbow alone is famously ambiguous, so it is read alongside silhouette
    (higher is better), Davies-Bouldin (lower is better) and Calinski-Harabasz
    (higher is better). Agreement across independent criteria is what justifies
    the choice, not any single curve.
    """
    rows = []
    for k in k_range:
        model = KMeans(n_clusters=k, random_state=cfg.RANDOM_STATE, n_init=25)
        labels = model.fit_predict(matrix)
        rows.append(
            {
                "k": k,
                "inertia": model.inertia_,
                "silhouette": silhouette_score(matrix, labels),
                "davies_bouldin": davies_bouldin_score(matrix, labels),
                "calinski_harabasz": calinski_harabasz_score(matrix, labels),
            }
        )
    return pd.DataFrame(rows).set_index("k")


def fit_kmeans(matrix: np.ndarray, k: int) -> tuple[KMeans, np.ndarray]:
    model = KMeans(n_clusters=k, random_state=cfg.RANDOM_STATE, n_init=50)
    return model, model.fit_predict(matrix)


def cross_check_hierarchical(matrix: np.ndarray, k: int) -> np.ndarray:
    """Ward linkage on the same matrix, as an independent cross-check.

    If a completely different algorithm recovers broadly the same partition, the
    structure is a property of the data rather than of K-Means' assumptions.
    """
    return AgglomerativeClustering(n_clusters=k, linkage="ward").fit_predict(matrix)


def stability_check(
    matrix: np.ndarray, k: int, n_runs: int = 20, sample_frac: float = 0.8
) -> dict[str, float]:
    """Subsample stability of the partition, measured with a chance-corrected index.

    Re-fits on random 80% subsamples (without replacement -- this is subsampling,
    not a bootstrap) and compares each refit against the full-data partition
    restricted to the same rows. A partition that dissolves under resampling is
    an artefact of the seed, not a segmentation.

    **Adjusted Rand Index, not raw co-membership agreement.** The raw agreement
    rate looks impressive but is not: with four clusters of these sizes, randomly
    permuting the labels already scores ~0.61, so the metric has almost no
    headroom and returns 0.95+ for every k in 3..8 -- it cannot tell a good k
    from a bad one. ARI subtracts that chance baseline, so 0 means "no better
    than random" and 1 means identical.

    Returns the mean and the worst run; the minimum is the honest number, since a
    partition is only as stable as its least stable refit.
    """
    rng = np.random.default_rng(cfg.RANDOM_STATE)
    n = len(matrix)
    _, base_labels = fit_kmeans(matrix, k)

    scores = []
    for _ in range(n_runs):
        idx = rng.choice(n, size=int(n * sample_frac), replace=False)
        model = KMeans(n_clusters=k, random_state=int(rng.integers(1e6)), n_init=10)
        labels = model.fit_predict(matrix[idx])
        # Compare partitions rather than label identity, since cluster numbering
        # is arbitrary between fits.
        scores.append(adjusted_rand_score(base_labels[idx], labels))
    return {"mean_ari": float(np.mean(scores)), "min_ari": float(np.min(scores))}


def profile_segments(frame: pd.DataFrame, labels: np.ndarray) -> pd.DataFrame:
    """Median profile per segment, on the original (un-logged) scale."""
    profiled = frame.copy()
    profiled["segment"] = labels
    summary = profiled.groupby("segment").median().round(2)
    summary.insert(0, "walkers", profiled.groupby("segment").size())
    summary.insert(1, "share", (summary["walkers"] / len(profiled)).map("{:.1%}".format))
    return summary


def pca_projection(matrix: np.ndarray) -> tuple[np.ndarray, PCA]:
    """Two-component projection, used only for visualising the fitted clusters.

    Clustering is done in the full feature space; PCA here is presentation, not
    preprocessing. Fitting K-Means on two components would discard variance that
    genuinely separates walkers.
    """
    pca = PCA(n_components=2, random_state=cfg.RANDOM_STATE)
    return pca.fit_transform(matrix), pca
