"""Predicting whether a walker goes passive in the 30 days after a cutoff.

Problem framing: pick a cutoff date, use the 30 days after it as
"future data", and predict the probability that a walker becomes
``activityTag = NotActive`` in that window.

The whole difficulty here is **leakage**, not model choice. Every feature must be
computable from data strictly before the cutoff, and the label must come only
from data strictly after it. Any feature built from the full-history Walker Basic
Info Table would already encode the answer -- ``activityTag`` in that table is
defined relative to ``TODAY``, which sits inside the label window.

Population choice
-----------------
Only walkers who showed at least one sign of life in the 60 days before the
cutoff are scored. Including everyone would make the label almost trivially 1
for the long tail of walkers who left months earlier, producing a model with a
flattering score that has learned nothing beyond "already gone stays gone".
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    classification_report,
    confusion_matrix,
    precision_recall_curve,
    roc_auc_score,
)
from sklearn.model_selection import StratifiedKFold, cross_val_predict, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from . import config as cfg
from .eda import won_pair_set


def build_features(
    walks: pd.DataFrame,
    demands: pd.DataFrame,
    walkers: pd.DataFrame,
    cutoff: dt.datetime,
) -> pd.DataFrame:
    """Features from strictly-before-cutoff data, one row per eligible walker."""
    past_walks = walks[walks["checkin_time"] < cutoff]
    past_bids = demands[demands["demand_time"] < cutoff]

    def window(frame: pd.DataFrame, col: str, days: int) -> pd.DataFrame:
        return frame[frame[col] >= cutoff - pd.Timedelta(days=days)]

    walk_group = past_walks.groupby("walker_id")
    bid_group = past_bids.groupby("walker_id")

    features = pd.DataFrame(
        {
            "walks_total": walk_group.size(),
            "walks_30d": window(past_walks, "checkin_time", 30).groupby("walker_id").size(),
            "walks_60d": window(past_walks, "checkin_time", 60).groupby("walker_id").size(),
            "walks_90d": window(past_walks, "checkin_time", 90).groupby("walker_id").size(),
            "active_days": walk_group["walk_date"].nunique(),
            "districts": walk_group["district"].nunique(),
            "first_walk": walk_group["checkin_time"].min(),
            "last_walk": walk_group["checkin_time"].max(),
            "bids_total": bid_group.size(),
            "bids_30d": window(past_bids, "demand_time", 30).groupby("walker_id").size(),
            "bids_60d": window(past_bids, "demand_time", 60).groupby("walker_id").size(),
            "last_bid": bid_group["demand_time"].max(),
        }
    )

    count_cols = [c for c in features.columns if c.startswith(("walks_", "bids_", "active_", "districts"))]
    features[count_cols] = features[count_cols].fillna(0)

    last_activity = features[["last_walk", "last_bid"]].max(axis=1)
    features["recency_days"] = (cutoff - last_activity).dt.days
    features["tenure_days"] = (cutoff - features["first_walk"]).dt.days.fillna(0)

    # Bidding effectiveness up to the cutoff -- the EDA showed this separates
    # walkers more sharply than volume does.
    #
    # Only walks observed *before* the cutoff may resolve a bid. Building the
    # won-pair set from the full walks table would mark a pre-cutoff bid as won
    # on the strength of a walk that happens after the cutoff -- which is proof
    # the walker was active inside the label window, i.e. the answer. The pair
    # semantics themselves live in eda.won_pair_set so this file cannot drift
    # from the EDA's definition of a won bid.
    won_pairs = won_pair_set(past_walks)
    past_bids = past_bids.assign(
        won=[(o, w) in won_pairs for o, w in zip(past_bids["order_id"], past_bids["walker_id"])]
    )
    features["bid_win_rate"] = past_bids.groupby("walker_id")["won"].mean()
    features["bids_won"] = past_bids.groupby("walker_id")["won"].sum()
    features[["bid_win_rate", "bids_won"]] = features[["bid_win_rate", "bids_won"]].fillna(0)

    # Trend: is the walker speeding up or slowing down going into the cutoff?
    features["walk_trend_30_over_90"] = features["walks_30d"] / features["walks_90d"].replace(0, np.nan)
    features["walk_trend_30_over_90"] = features["walk_trend_30_over_90"].fillna(0)

    features["walks_per_active_day"] = (
        features["walks_total"] / features["active_days"].replace(0, np.nan)
    ).fillna(0)

    # Static attributes known at signup.
    roster = walkers.set_index("walker_id")
    features = features.join(roster[["gender"]], how="left")
    # Off-roster walkers have no gender on record, so the comparison yields NA;
    # a missing value is treated as "not female" rather than propagated, since
    # the flag is only a coarse control and 63% of activity is off-roster.
    features["is_female"] = features["gender"].eq("Female").fillna(False).astype(int)
    features["in_roster"] = features.index.isin(roster.index).astype(int)

    return features.drop(columns=["first_walk", "last_walk", "last_bid", "gender"])


def build_label(
    walks: pd.DataFrame, demands: pd.DataFrame, index: pd.Index, cutoff: dt.datetime
) -> pd.Series:
    """1 if the walker had no walk and no demand in the 30 days after the cutoff.

    This mirrors the ``activityTag = NotActive`` definition from the Walker Basic
    Info Table, but evaluated on the future window instead of relative to TODAY.
    """
    end = cutoff + pd.Timedelta(days=cfg.ACTIVITY_WINDOW_DAYS)

    future_walkers = set(
        walks.loc[walks["checkin_time"].between(cutoff, end, inclusive="left"), "walker_id"]
    )
    future_bidders = set(
        demands.loc[demands["demand_time"].between(cutoff, end, inclusive="left"), "walker_id"]
    )
    active = future_walkers | future_bidders
    return pd.Series((~index.isin(active)).astype(int), index=index, name="went_passive")


def eligible_population(
    walks: pd.DataFrame, demands: pd.DataFrame, cutoff: dt.datetime
) -> pd.Index:
    """Walkers with any activity in the 60 days before the cutoff."""
    start = cutoff - pd.Timedelta(days=cfg.ELIGIBILITY_LOOKBACK_DAYS)
    recent_walkers = set(
        walks.loc[walks["checkin_time"].between(start, cutoff, inclusive="left"), "walker_id"]
    )
    recent_bidders = set(
        demands.loc[demands["demand_time"].between(start, cutoff, inclusive="left"), "walker_id"]
    )
    return pd.Index(sorted(recent_walkers | recent_bidders), name="walker_id")


def build_dataset(
    walks: pd.DataFrame,
    demands: pd.DataFrame,
    walkers: pd.DataFrame,
    cutoff: dt.datetime | None = None,
) -> tuple[pd.DataFrame, pd.Series]:
    cutoff = cutoff or cfg.ML_CUTOFF
    population = eligible_population(walks, demands, cutoff)
    features = build_features(walks, demands, walkers, cutoff).reindex(population).fillna(0)
    label = build_label(walks, demands, population, cutoff)
    return features, label


class RecencyOnly(BaseEstimator, TransformerMixin):
    """Keep only ``recency_days``.

    A deliberately strong baseline. Permutation importance shows recency
    dominating every other feature, so the honest question is not "does the
    model beat a coin flip" but "do the other 16 features earn their place
    against days-since-last-activity alone".
    """

    def fit(self, X, y=None):
        return self

    #: Position of ``recency_days`` in the frame built by :func:`build_features`,
    #: used only when the transformer is handed a bare array instead of a frame.
    RECENCY_COLUMN = 9

    def transform(self, X):
        if hasattr(X, "columns"):
            return np.asarray(X[["recency_days"]])
        return np.asarray(X[:, [self.RECENCY_COLUMN]])


def make_models() -> dict[str, Pipeline]:
    """Baseline first, then increasing capacity.

    ``class_weight="balanced"`` on the two linear/tree models rather than
    resampling: it is deterministic and keeps the probability outputs usable for
    ranking, which is how this model would actually be consumed.
    """
    impute_scale = [("impute", SimpleImputer(strategy="median")), ("scale", StandardScaler())]
    return {
        "Baseline (majority class)": Pipeline(
            [("impute", SimpleImputer(strategy="median")),
             ("model", DummyClassifier(strategy="most_frequent"))]
        ),
        "Recency only (1 feature)": Pipeline(
            [("select", RecencyOnly()), ("scale", StandardScaler()),
             ("model", LogisticRegression(max_iter=2000, class_weight="balanced",
                                          random_state=cfg.RANDOM_STATE))]
        ),
        "Logistic Regression": Pipeline(
            impute_scale
            + [("model", LogisticRegression(max_iter=2000, class_weight="balanced",
                                            random_state=cfg.RANDOM_STATE))]
        ),
        "Random Forest": Pipeline(
            [("impute", SimpleImputer(strategy="median")),
             ("model", RandomForestClassifier(n_estimators=400, min_samples_leaf=5,
                                              class_weight="balanced_subsample",
                                              random_state=cfg.RANDOM_STATE, n_jobs=-1))]
        ),
        "Gradient Boosting": Pipeline(
            [("impute", SimpleImputer(strategy="median")),
             ("model", GradientBoostingClassifier(random_state=cfg.RANDOM_STATE))]
        ),
    }


def evaluate(models: dict[str, Pipeline], X: pd.DataFrame, y: pd.Series, cv_splits: int = 5) -> pd.DataFrame:
    """Cross-validated ROC-AUC, PR-AUC and Brier score.

    Cross-validation rather than a single split: with only a few hundred walkers
    a single hold-out is noisy enough that model ranking would depend on the
    seed. Stratified folds keep the class balance stable across folds.
    """
    cv = StratifiedKFold(n_splits=cv_splits, shuffle=True, random_state=cfg.RANDOM_STATE)
    rows = []
    for name, pipeline in models.items():
        proba = cross_val_predict(pipeline, X, y, cv=cv, method="predict_proba")[:, 1]
        rows.append(
            {
                "model": name,
                "ROC-AUC": roc_auc_score(y, proba),
                "PR-AUC": average_precision_score(y, proba),
                "Brier": brier_score_loss(y, proba),
            }
        )
    return pd.DataFrame(rows).set_index("model").round(3)


def cv_probabilities(pipeline: Pipeline, X: pd.DataFrame, y: pd.Series, cv_splits: int = 5) -> np.ndarray:
    cv = StratifiedKFold(n_splits=cv_splits, shuffle=True, random_state=cfg.RANDOM_STATE)
    return cross_val_predict(pipeline, X, y, cv=cv, method="predict_proba")[:, 1]


def threshold_table(y: pd.Series, proba: np.ndarray, thresholds=(0.3, 0.4, 0.5, 0.6, 0.7)) -> pd.DataFrame:
    """Precision/recall trade-off, since the operating point is a business call."""
    rows = []
    for t in thresholds:
        pred = (proba >= t).astype(int)
        tn, fp, fn, tp = confusion_matrix(y, pred, labels=[0, 1]).ravel()
        rows.append(
            {
                "threshold": t,
                "flagged": int(tp + fp),
                "precision": tp / (tp + fp) if (tp + fp) else np.nan,
                "recall": tp / (tp + fn) if (tp + fn) else np.nan,
                "false_alarms": int(fp),
                "missed": int(fn),
            }
        )
    return pd.DataFrame(rows).set_index("threshold").round(3)


def permutation_importance_frame(pipeline: Pipeline, X: pd.DataFrame, y: pd.Series) -> pd.DataFrame:
    """Permutation importance on a held-out split.

    Preferred over tree ``feature_importances_``, which is biased toward
    high-cardinality continuous features and says nothing about generalisation.
    """
    from sklearn.inspection import permutation_importance

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.3, stratify=y, random_state=cfg.RANDOM_STATE
    )
    pipeline.fit(X_train, y_train)
    result = permutation_importance(
        pipeline, X_test, y_test, n_repeats=20,
        random_state=cfg.RANDOM_STATE, scoring="roc_auc",
    )
    return (
        pd.DataFrame({"feature": X.columns, "importance": result.importances_mean,
                      "std": result.importances_std})
        .sort_values("importance", ascending=False)
        .set_index("feature")
    )


def rolling_origin_check(
    walks: pd.DataFrame,
    demands: pd.DataFrame,
    walkers: pd.DataFrame,
    cutoffs: list[dt.datetime],
    model: str = "Gradient Boosting",
) -> pd.DataFrame:
    """Refit at several cutoffs to see whether performance is cutoff-specific.

    A single cutoff is one sample. If the score swings wildly across nearby
    cutoffs, the headline number is luck rather than signal.

    ``model`` names which entry of :func:`make_models` is refit, and is recorded
    on ``.attrs["model"]`` so a reader of the table cannot mistake the band for a
    re-test of a *different* estimator. The default is Gradient Boosting, held
    constant across cutoffs for comparability -- but note it is the weakest
    non-trivial model at the primary cutoff, so the band it produces is a
    conservative floor rather than a check on the headline recency rule.
    """
    rows = []
    for cutoff in cutoffs:
        X, y = build_dataset(walks, demands, walkers, cutoff)
        if y.nunique() < 2 or len(y) < 50:
            continue
        pipeline = make_models()[model]
        proba = cv_probabilities(pipeline, X, y)
        rows.append(
            {
                "cutoff": cutoff.date(),
                "walkers": len(y),
                "passive_rate": y.mean(),
                "ROC-AUC": roc_auc_score(y, proba),
                "PR-AUC": average_precision_score(y, proba),
            }
        )
    out = pd.DataFrame(rows).set_index("cutoff").round(3)
    out.attrs["model"] = model
    return out
