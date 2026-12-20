# Model Card — 30-Day Walker Passivity Prediction

Implementation: [`src/walker_analytics/ml.py`](../src/walker_analytics/ml.py).
Notebook: [`05_segmentation_and_ml.ipynb`](../notebooks/05_segmentation_and_ml.ipynb), Part B.

## Purpose

Predict the probability that a walker becomes `activityTag = NotActive` — no walk
and no demand — in the 30 days after a chosen cutoff date.

Intended use: **ranking walkers for retention outreach.** Not intended for any
decision about pay, access, or account status.

## Setup

| | |
|---|---|
| Cutoff | **2021-01-27** |
| Label window | 2021-01-27 → 2021-02-26 |
| Population | 387 walkers with activity in the 60 days before the cutoff |
| Positive class | Went passive — **187 (48.3%)** |
| Features | 17, all computed strictly before the cutoff |
| Validation | 5-fold stratified cross-validation |

**Why this cutoff.** It is exactly 30 days before `TODAY` (2021-02-26), the latest
date for which the entire label window is observable. Any later cutoff would
truncate the window and mark walkers passive simply because the data ends.

## Leakage control

This is the part of the problem that is actually difficult; the modelling is routine
by comparison.

**The trap.** The obvious approach is to feed the Walker Basic Info Table into a
classifier. That leaks catastrophically — `activityTag`, `lastMonthWalks` and
`lastWalkTime` are all defined relative to `TODAY`, which sits **inside** the label
window. `activityTag` *is* the answer.

**The rule.** Every feature is recomputed from scratch using only rows strictly
before the cutoff. The label uses only rows strictly after it. The two never touch.

**Where that is easy to get wrong.** `bid_win_rate` and `bids_won` are the
dangerous features, because a bid and the walk that settles it are different rows
with different timestamps. Resolving bids against the *whole* walks table marks a
pre-cutoff bid as won on the strength of a post-cutoff walk — and winning a bid
after the cutoff is direct evidence the walker was active inside the label window.
The won-pair set is therefore built from pre-cutoff walks only.

This is enforced by two tests rather than by care alone
([`tests/test_ml_and_features.py`](../tests/test_ml_and_features.py)):

| Test | What it pins |
|---|---|
| `test_features_ignore_everything_after_the_cutoff` | Appending arbitrary post-cutoff activity moves no feature |
| `test_a_post_cutoff_walk_cannot_settle_a_pre_cutoff_bid` | The won-pair path specifically — a future walk that *resolves an unresolved bid* must not move `bid_win_rate` |

The second test exists because the first cannot reach that path: appending an
arbitrary future walk introduces no new (order, walker) pair, so it passes whether
or not the leak is present. Catching it needs a walk that settles a *specific*
bid the walker had not yet won.

**Population choice.** Only walkers with a sign of life in the 60 days before the
cutoff are scored. Scoring all 1,670 would make the label trivially 1 for the long
tail who left months earlier — the model would post ~0.95 AUC by learning "already
gone stays gone", which is both useless and dishonest. Restricting to a
recently-active population makes the problem genuinely hard and the output
genuinely useful: these are the walkers where an intervention could still matter.

A side effect is a near-balanced 48.3% positive rate, which the eligibility filter
produced rather than any resampling.

## Features

| Group | Features |
|---|---|
| Volume | `walks_total`, `walks_30d`, `walks_60d`, `walks_90d`, `active_days` |
| Bidding | `bids_total`, `bids_30d`, `bids_60d`, `bids_won`, `bid_win_rate` |
| Recency / tenure | `recency_days`, `tenure_days` |
| Shape | `walks_per_active_day`, `walk_trend_30_over_90`, `districts` |
| Static | `is_female`, `in_roster` |

## Results

| Model | ROC-AUC | PR-AUC | Brier |
|---|---|---|---|
| Baseline (majority class) | 0.500 | 0.483 | 0.483 |
| **Recency only (1 feature)** | **0.861** | 0.833 | 0.157 |
| Logistic Regression (17 features) | 0.855 | **0.834** | 0.156 |
| Random Forest | 0.852 | 0.824 | **0.155** |
| Gradient Boosting | 0.835 | 0.799 | 0.174 |

### The headline result is negative, and it is reported as such

**A single feature — days since last activity — matches or beats every
multi-feature model.**

Three things follow:

1. **The other 16 features are largely redundant with recency.** Walk counts in
   30/60/90-day windows, bid counts and trend ratios are all different views of
   the same "is this walker still showing up" signal.
2. **Gradient Boosting is the worst non-trivial model here** (0.835). With 387 rows
   and one dominant signal, the extra capacity fits noise. Complexity is not a free
   upgrade.
3. **The deployable artefact is a rule, not a model.** "Flag walkers whose last
   activity was more than N days ago" needs no serving infrastructure, no
   retraining and no feature pipeline, and performs the same. For the platform that is
   worth far more than a 0.006 AUC delta.

Permutation importance confirms it: `recency_days` costs **0.173** AUC when
shuffled; `walks_30d`, the next feature, costs **0.041**. Everything below is
within noise of zero.

Permutation importance is used in preference to tree `feature_importances_`, which
is biased toward high-cardinality continuous features and measures split usage on
training data rather than effect on generalisation.

## Robustness across cutoffs

A single cutoff is a single sample. Refitting at four monthly cutoffs:

| Cutoff | Walkers | Passive rate | ROC-AUC | PR-AUC |
|---|---|---|---|---|
| 2020-10-27 | 450 | 51.3% | 0.794 | 0.768 |
| 2020-11-27 | 475 | 58.9% | 0.807 | 0.816 |
| 2020-12-27 | 459 | 59.0% | 0.859 | 0.874 |
| 2021-01-27 | 387 | 48.3% | 0.835 | 0.799 |

**Read this table for what it is.** It refits **Gradient Boosting**, held constant
across cutoffs so the four rows are comparable — but Gradient Boosting is the
*weakest* non-trivial model at the primary cutoff (0.835 against the recency rule's
0.861), and the 0.835 row above is the same 0.835 as the model table, which
confirms the estimator. So this band is a **conservative floor on stability, not a
re-test of the 0.861 headline**; the recency rule is not evaluated at the other
three cutoffs. `rolling_origin_check(..., model=...)` takes the estimator as an
argument and records it on `.attrs["model"]` so the table cannot be misread.

Performance holds in a **0.794–0.859** band, so nothing collapses at any cutoff.
The spread is also a reminder that the third decimal place is not meaningful.

## Choosing an operating point

ROC-AUC summarises all thresholds at once, which is useful for comparing models and
useless for deploying one.

| Threshold | Flagged | Precision | Recall | False alarms | Missed |
|---|---|---|---|---|---|
| 0.3 | 259 | 0.656 | **0.909** | 89 | 17 |
| 0.4 | 213 | 0.732 | 0.834 | 57 | 31 |
| 0.5 | 178 | 0.803 | 0.765 | 35 | 44 |
| 0.6 | 150 | 0.800 | 0.642 | 30 | 67 |
| 0.7 | 124 | **0.847** | 0.561 | 19 | 82 |

**Recommended: ~0.3.** For walker retention the costs are asymmetric — a push
notification or bonus to someone who was staying anyway is nearly free, while
losing a trained walker is expensive. Catching 91% of churners for 89 false alarms
is the right trade. That reasoning, not the AUC, is what should drive the choice.

### Accuracy is deliberately not reported

It would be misleading even at this near-balanced 48% base rate, and actively
deceptive on the real population where the passive rate is far higher. PR-AUC and
the explicit precision/recall table describe what the model actually does for a
retention team.

## Limitations

1. **One cutoff, 387 walkers.** Small enough that 0.85 vs 0.86 is noise. The
   rolling-origin check mitigates but does not remove this — and, as flagged above,
   it re-tests Gradient Boosting rather than the headline recency rule.
2. **The model is a recency rule.** Useful, but it tells the platform nothing it could
   not compute in SQL.
3. **The 8-month demand window** means bidding features are unavailable for walkers
   whose history predates July 2020.
4. **Only 355 of 1,129 active walkers are in the roster**, so demographics are
   missing for most of the population. `in_roster` appears in the top features,
   which is itself a warning that roster membership correlates with something
   unmodelled — likely recency of joining.
5. **No economic data.** Earnings per walk, cancellations, owner complaints and
   rating events over time are absent. These are the features most likely to add
   signal beyond recency, because they describe *why* a walker would leave rather
   than just that they are drifting.
6. **Correlation, not causation.** The model ranks risk; it says nothing about
   whether any intervention would change an outcome. Establishing that needs a
   holdout experiment, not a better classifier.

## Fairness note

`is_female` is included as a control but has negligible importance. It should
**not** be used in any deployed version: there is no operational reason to
condition retention spend on gender, and doing so would be both legally and
ethically indefensible. The same applies to any district-derived proxy.

## What I would build next

Reframe from *"who will go passive"* to **"who is worth intervening on"** — an
uplift model rather than a churn classifier, since the current model happily
flags walkers who were always going to leave.

Combined with the segmentation, the practical target is already narrow: the 47
scored **Occasional Opportunists** (mean risk 0.60) — walkers who can
demonstrably win work, are drifting as a group, and are few enough to contact
individually.
