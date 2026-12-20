# Walker Segmentation — Method and Profiles

Implementation: [`src/walker_analytics/segmentation.py`](../src/walker_analytics/segmentation.py).
Notebook: [`05_segmentation_and_ml.ipynb`](../notebooks/05_segmentation_and_ml.ipynb), Part A.

## Objective

The problem statement asks for a segmentation that is deliberately different
from the Walker Basic Cohort section.

| | Cohort table | This segmentation |
|---|---|---|
| Unit | a **service** | a **walker** |
| Basis | recency rules between consecutive walks | full behavioural profile |
| Membership | changes month to month | one segment per walker |

## Population

**450 walkers** — every roster walker with at least one walk or bid.

The 280 who never transacted are excluded. They are not a segment to be
*discovered*: they are a known group, already quantified in notebook 02, and
leaving them in would guarantee the algorithm's first split is simply "did
nothing", crowding the real structure into the remainder.

## Feature selection

Eight features, each covering a **distinct behavioural dimension**. The goal is
coverage of different axes rather than maximum information, since correlated
features let one dimension dominate a distance metric.

| Feature | Dimension | Why |
|---|---|---|
| `totalWalks` | volume | Work actually delivered |
| `activeLifeTime` | tenure | Days between first and last activity |
| `totalActiveDayCount` | spread | Separates a burst from steady work |
| `dailyWalkAverage` | intensity | Part-timer vs full-timer shape |
| `differentDistrictCount` | flexibility | Geography matters enormously (notebook 04, Analysis 4) |
| `recencyDays` | churn axis | Days since last activity |
| `totalDemandCount` | bidding effort | How hard the walker hunts for work |
| `bidWinRate` | bidding effectiveness | The cold-start axis from notebook 04 |

### Deliberately excluded

| Excluded | Reason |
|---|---|
| `lifetime`, `firstWalkAfterSignup` | Only defined for roster walkers with walks; would cut the population from 450 to 355 |
| `lastMonthWalks` | Nearly collinear with `recencyDays` |
| `walkFrequency` | A ratio of two features already present |
| `gender` | No behavioural justification. Segmenting people on a protected attribute would produce recommendations a platform should not act on |

## Preprocessing

**1 · `log1p` on the skewed counts** (`totalWalks`, `totalActiveDayCount`,
`totalDemandCount`, `activeLifeTime`, `recencyDays`).

The counts are extremely right-skewed — one walker has 595 walks against a median
of 3. Untransformed, that single walker would define an entire principal axis.

**2 · `StandardScaler` on everything.**

K-Means minimises squared Euclidean distance, so `totalDemandCount` (range 0–489)
would outweigh `bidWinRate` (range 0–1) by roughly five orders of magnitude in the
objective. **Scaling is not optional for distance-based clustering.**

## Choosing k

Four criteria read together, because the elbow alone is notoriously ambiguous.

| k | Inertia | Silhouette | Davies–Bouldin | Calinski–Harabasz |
|---|---|---|---|---|
| 2 | 2327.9 | 0.308 | 1.221 | 244.8 |
| 3 | 1689.1 | 0.351 | 1.134 | **252.9** |
| **4** | **1354.0** | **0.372** | 1.181 | 246.6 |
| 5 | 1160.7 | 0.356 | **1.093** | 233.8 |
| 6 | 1045.9 | 0.360 | 1.174 | 216.9 |

**k = 4 chosen.**

- **Silhouette peaks at k=4** — the measure most directly about cluster separation.
- **Inertia** shows its last large drop between k=3 and k=4 (1689 → 1354), then
  flattens. That is the elbow.
- **Calinski–Harabasz** peaks at k=3 with k=4 close behind.
- **Davies–Bouldin** mildly prefers k=5.

The criteria do not agree unanimously, which is normal and worth stating rather
than hiding. Three of four point at k=3 or k=4. k=4 wins the silhouette and yields
four operationally distinct groups, whereas k=5 splits an already small group
without adding an actionable distinction.

## Validating the partition

Two checks before interpreting anything.

| Check | Result | Reading |
|---|---|---|
| Subsample stability, mean ARI over 20 refits on 80% | **0.976** (worst refit 0.937) | Not an artefact of the random seed |
| Adjusted Rand Index vs Ward hierarchical clustering | **0.835** | A different algorithm with different assumptions recovers substantially the same partition |

**Both numbers are chance-corrected, deliberately.** The obvious stability measure
— the share of point *pairs* that stay together across refits — reads 0.990 here
and means much less than it looks. Randomly permuting the labels while preserving
cluster sizes already scores **0.609** on that measure, and it returns 0.95+ for
every k from 3 to 8, so it cannot distinguish a good k from a bad one. The
Adjusted Rand Index subtracts that baseline: 0 is chance, 1 is identical. Reporting
the worst refit alongside the mean matters too, since a partition is only as
stable as its least stable resample.

The Ward cross-check matters most of the two. K-Means assumes roughly spherical,
similarly-sized clusters; Ward linkage does not. Strong agreement means the
structure is a property of the data, not of the method.

### Sensitivity to excluding the 280

That exclusion is the biggest judgement call in Part A, so it is measured rather
than asserted. Refitting k=4 on all 730 roster walkers:

| | Segment sizes | ARI vs the published partition (shared 450 walkers) |
|---|---|---|
| Published (450 transacting walkers) | 160 / 78 / 95 / 117 | — |
| All 730 walkers | **413** / 74 / 118 / 125 | **0.763** |

The 413-walker cluster is exactly the "did nothing" absorber predicted above: it
swallows the 280 plus most of the Lapsed Trialists, and the remaining structure is
squeezed into three small groups. ARI 0.763 says this is a real fork in the road,
not a cosmetic one — so a reader who would have included them now knows the size
of the disagreement.

PCA (75% of variance in 2 components) is used **only for visualisation**.
Clustering runs in the full 8-dimensional space — fitting on two components would
discard variance that genuinely separates walkers.

## The four segments

Medians per segment, on the original scale.

| | Core Professionals | Occasional Opportunists | Lapsed Trialists | Never-Started Bidders |
|---|---|---|---|---|
| **Walkers** | 78 (17%) | 117 (26%) | 160 (36%) | 95 (21%) |
| `totalWalks` | 27 | 3 | 4 | **0** |
| `activeLifeTime` | 166 | 20 | 21 | 0 |
| `totalActiveDayCount` | 23 | 2 | 4 | 0 |
| `dailyWalkAverage` | 1.22 | 1.00 | 1.00 | 0 |
| `differentDistrictCount` | 2 | 1 | 1 | 0 |
| `recencyDays` | **14** | 79 | **394** | 102 |
| `totalDemandCount` | 39 | 9 | 0 | 2 |
| `bidWinRate` | **0.25** | 0.20 | 0.00 | **0.00** |

---

### Core Professionals — 78 walkers (17%)

Median 27 walks over a 166-day active life, 39 bids at a 25% win rate, active
within the last 14 days, working across 2 districts.

The operational backbone: 17% of active walkers delivering close to seven times the
median volume of the next segment (27 walks against the Lapsed Trialists' 4), and
the only segment that is genuinely current.

> **Action.** Protect them. A churn alert on this group is worth acting on
> immediately — replacing one costs many recruits. They are also the natural pool
> for a preferred-walker programme, given that `ispreferred` nearly triples the
> win rate.

### Occasional Opportunists — 117 walkers (26%)

Median 3 walks, 9 bids, **20% win rate** — close to the Core group — but last
active 79 days ago.

They *can* win work; they barely engage. Highest-upside segment: the capability is
proven, the frequency is not.

> **Action.** The best reactivation target. Nudging frequency in someone who
> already knows how to win a bid is a far smaller ask than teaching a beginner to
> convert.

### Lapsed Trialists — 160 walkers (36%)

Median 4 walks, **zero bids**, last active **394 days** ago.

The largest segment. A few walks over a year ago and never used the bidding pool.
The zero demand count is partly structural — the demands table starts July 2020
and these walkers were gone before then.

> **Action.** Effectively written off. Worth one low-cost win-back test to size the
> opportunity, but not sustained investment.

### Never-Started Bidders — 95 walkers (21%)

**Zero walks. Zero active days.** Median 2 bids, **0% win rate**, last seen 102
days ago.

Signed up, bid once or twice, lost every time, left having never completed a
single service.

> **Action.** The highest-value intervention available. The platform has already
> spent onboarding effort on each of these walkers and received zero services in
> return. Guaranteeing a first match — reserving low-risk orders for unrated
> walkers, or weighting matching toward them — converts sunk cost into supply.

---

## Why this segmentation is worth trusting

**The algorithm independently rediscovered the cold-start trap.** Nothing in the
feature set told it to look for "walkers who bid and never won" — Segment 2 emerged
from the geometry. Two independent methods, the bid-outcome analysis in notebook 04
and unsupervised clustering here, identify the same failure mode.

It is also corroborated a third time by the passivity model in Part B, whose risk
scores order the segments exactly as their profiles predict:

| Segment | Walkers scored | Mean predicted passivity risk |
|---|---|---|
| Never-Started Bidders | 20 | 0.82 |
| Occasional Opportunists | 47 | 0.60 |
| Core Professionals | 50 | 0.33 |

Only 117 of the 450 segmented walkers appear in this join: the model scores
walkers with activity in the 60 days before its cutoff, and Lapsed Trialists
(median recency 394 days) fall outside it entirely — the eligibility filter
working as intended, not a join failure. The Never-Started mean rests on 20
walkers, so read it as a direction rather than a point estimate.

## Limitations

1. **450 walkers is small** for a clustering problem, and the 280 excluded walkers
   are a judgement call — quantified above at ARI 0.763 against the alternative,
   which is a large enough difference that a reader is entitled to disagree.
2. **`recencyDays` carries a lot of the separation.** It is the strongest single
   variable in the model too. A recency-free segmentation would be a useful
   robustness check.
3. **Roster-only.** The 774 off-roster walkers in `walks` are excluded because the
   segmentation joins to the Basic Info Table. Extending it to all 1,670 would need
   the features rebuilt from raw activity.
4. **No economic dimension.** Earnings, cancellations and complaint history are
   absent, and are the features most likely to reveal *why* a segment behaves as it
   does rather than just how.
