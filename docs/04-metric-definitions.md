# Metric Definitions — Walker Basic Info Table

Exact definition of all 21 columns. Implementation:
[`src/walker_analytics/walker_info.py`](../src/walker_analytics/walker_info.py).

**Index:** `walkerId` — the 730 walkers in `walkers.csv`
(see [Assumption 3](01-assumptions-and-adjustments.md#3--the-walker-basic-info-table-is-indexed-on-the-730-walker-roster)).
**Reference date:** `TODAY = 2021-02-26 17:45:00`.

---

## Volume and timing

| Column | Definition | Null when | Notes |
|---|---|---|---|
| `totalWalks` | `count(walks)` per walker | never (0) | Mean 9.28, median 0 |
| `firstWalkTime` | `min(checkin_time)` | no walks | 355 populated |
| `lastWalkTime` | `max(checkin_time)` | no walks | 355 populated |
| `signupTime` | from `walkers.csv` | never | All 730 parse cleanly |
| `lastMonthWalks` | walks where `checkin_time > TODAY − 30d` | never (0) | |
| `totalActiveDayCount` | `nunique(calendar date with a walk)` | never (0) | Distinct **days**, not walks |
| `differentDistrictCount` | `nunique(district)` | never (0) | Uses harmonised district names ([Assumption 8](01-assumptions-and-adjustments.md#8--district-names-are-harmonised-across-all-three-tables)) |

`checkin_time` is used as the service timestamp throughout, not `end_time`. It has
complete coverage and correct ordering, whereas the derived duration shows
`end_time` running before `checkin_time` on 1,345 rows.

---

## Derived durations

### `lifetime`
```
lastWalkTime − signupTime, in whole days
```
**`NaN` for the 375 walkers who never walked.** Filling with `0` would assert they
churned on their signup day, and would drag the population mean from **102.2** to
**49.7** days — flipping `averageLifetime` for walkers near the boundary.

### `firstWalkAfterSignup`
```
firstWalkTime − signupTime, in whole days
```
Negative for 2 walkers whose first walk precedes their signup — left as-is and
recorded as a data quality note.

### `activeLifeTime`
```
max(lastWalkTime, lastDemandTime) − firstWalkTime, in whole days
```
Uses the later of the two activity signals per the metric definition. `0` for a walker with a
single active day.

---

## Tags

### `didDemandOrWalk` → `Yes` / `No`
`Yes` if the walker has at least one walk **or** at least one demand.
**280 walkers (38%) are `No`** — the onboarding funnel result.

### `activityTag` → `Active` / `NotActive`
`Active` if there is a walk **or** a demand in the 30 days before `TODAY`.

Bidding counts as activity because the definition includes both a demand and a walk, and
because a walker who bids without winning is engaged but failing — precisely the
group most at risk. **45 of the 100 Active walkers qualify on bidding alone.**

### `firstWalkInWeek` → `Yes` / `No`
`Yes` if `firstWalkAfterSignup ≤ 7`. Walkers who never walked are `No` — they did
not walk in their first week.

### `averageWalk` → `More` / `Less`
`More` if `totalWalks > mean(totalWalks over all 730)`.

Zero-walk walkers are included in the mean: a walker with no walks genuinely did
fewer than average. The mean (9.28) sits far above the median (0) because of the
280 inactive walkers plus a long right tail, so the notebook reports both.

### `averageLifetime` → `More` / `Less` / `NA`
`More` if `lifetime > mean(lifetime over walkers who have one)`.

**Different denominator from `averageWalk`, deliberately.** A walker with no
lifetime cannot be above or below a mean, so they get `NA` rather than a forced
`Less`.

---

## Rates

### `walkFrequency`
```
activeLifeTime / totalActiveDayCount
```
Active-life days per active day — the specified formula, used verbatim. `NaN` when
`totalActiveDayCount = 0`. A walker with one active day gives `0/1 = 0`, correctly
read as "no gap observed yet".

Note this is **not** the mean gap between active days, which would divide by
`totalActiveDayCount − 1`; and the numerator runs to the later of the last walk and
last demand while the denominator counts walk days only, so a walker who keeps
bidding after their last walk scores higher. Both are consequences of the specified
formula rather than choices, but they matter when reading the column as a cadence.

### `dailyWalkAverage`
```
totalWalks / totalActiveDayCount
```
Walks per working day — the part-timer vs full-timer shape. `NaN` when there are
no active days.

Both guard the zero denominator explicitly; neither can produce `inf`.

---

## Demand metrics

All five are bounded by the demand table's coverage
([Assumption 4](01-assumptions-and-adjustments.md#4--demand-derived-metrics-are-computed-only-from-2020-07-01)):
**demands exist only from 2020-07-01**, while walks start 2019-01-03.

| Column | Definition |
|---|---|
| `totalDemandCount` | `count(demands)` per walker |
| `last30DaysDemandCount` | demands where `demand_time > TODAY − 30d` |
| `weeklyAverageDemandCount` | mean demands per ISO week, **over active weeks only** |

### `weeklyAverageDemandCount`
The metric definition specifies the average demand count in a walker's active
weeks (weeks in which they made walk demands). The denominator is therefore the number of distinct
ISO weeks containing at least one bid — **not** calendar weeks since signup, which
would give a much smaller and differently-meaning number.

### `walksWithNoDemands`
```
count(walks on/after 2020-07-01 whose walking_id is not in demands.order_id)
```

The window restriction is essential. Inside it, 93.9% of walks match a bid; before
it, 0.4% can. Without the restriction the metric reports **3,682** instead of
**253** — 3,429 of them pure artefact of where the export was cut.

Inside the window, an unmatched walk plausibly means an **administratively
assigned** service rather than one a walker bid for, which makes it a genuinely
interesting quantity: 45 walkers have at least one.

---

## Reconciliation

Asserted in notebook 02 via `walker_info.reconciliation()`; the notebook halts if
any check fails.

| Check | Expected |
|---|---|
| Row count | 730 |
| `didDemandOrWalk == 'No'` | 280 |
| Walkers with ≥ 1 walk | 355 |
| Duplicate index entries | 0 |
| `activityTag` outside {Active, NotActive} | 0 |
| Walkers with 0 walks but a `firstWalkTime` | 0 |
