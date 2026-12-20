# Assumptions and Adjustments

The source data is a real-world marketplace extract in which some metric
definitions are left partly ambiguous, so every assumption is stated and justified
rather than left implicit. Each one below is evidenced by an executed cell in
[`notebooks/01_data_audit_and_assumptions.ipynb`](../notebooks/01_data_audit_and_assumptions.ipynb).
Each is stated as **claim → evidence → decision → impact if wrong**, and every
threshold is defined once in [`src/walker_analytics/config.py`](../src/walker_analytics/config.py) so it
can be changed and the whole project re-run.

---

## Summary

| # | Assumption | Where it bites |
|---|---|---|
| 1 | `TODAY = 2021-02-26` | Every recency metric, `activityTag`, the ML cutoff |
| 2 | Timestamps are naive Europe/Istanbul local time | Hour-of-day analysis |
| 3 | The Basic Info Table is indexed on the 730-walker roster | The Basic Info Table's entire scope |
| 4 | Demand-derived metrics only from 2020-07-01 | `walksWithNoDemands`, `activityTag` |
| 5 | Durations outside 5–240 min are nulled, not clipped | Every duration statistic |
| 6 | Distances valid within 0–20 km; zeros retained | Distance statistics |
| 7 | Gender and province casing variants are one category | Categorical breakdowns |
| 8 | District spellings harmonised across all three tables | Every geographic aggregate |
| 9 | Rating `(0.0, 0)` means *unrated* → `NaN` | Rating analysis, ML features |
| 10 | Coordinates outside Istanbul are failed GPS fixes | Any spatial work |
| 11 | `walks.walking_id == demands.order_id` is the bid→walk link | Win rates, `walksWithNoDemands` |
| 12 | The cohort table covers all walks, not just the roster | The Cohort Table's scope |

---

## 1 · "Today" is 2021-02-26

**Claim.** The dataset is historical; recency metrics must be measured against the
end of the data, not the real clock.

**Evidence.** The problem statement anchors "today" to the latest walk time
because the dataset is historic. The latest walk check-in is
`2021-02-26 17:45:00` and the latest demand is `2021-02-26 17:44:05`
— within a minute of each other, which indicates the extract was cut at a single
moment rather than the tables being sampled independently.

**Decision.** `config.TODAY = 2021-02-26 17:45:00`.

**Impact if wrong.** `lastMonthWalks`, `activityTag`, `last30DaysDemandCount` and
the entire ML label window shift. Using the real clock would mark all 730 walkers
`NotActive` and make the model meaningless.

---

## 2 · Timestamps are naive Europe/Istanbul local time

**Claim.** No timestamp carries a timezone offset; they are local wall-clock times.

**Evidence.** No value in any of the four datetime columns has an offset or `Z`
suffix. The hour-of-day distribution of walks peaks at 06:00–07:00 and 15:00–16:00
(notebook 04, Analysis 5), which matches Turkish dog-walking behaviour — before
work and mid-afternoon. Under UTC those peaks would fall at 09:00 and 18:00, which
is a less natural reading, and the near-zero activity at 20:00–03:00 would become
23:00–06:00.

**Decision.** Parse as naive local time; do no timezone conversion.

**Impact if wrong.** All hour-of-day conclusions shift by up to 3 hours. Daily
aggregates are unaffected because the shift is uniform.

---

## 3 · The Walker Basic Info Table is indexed on the 730-walker roster

**This is the most consequential decision in the project.**

**Claim.** The three files do not describe the same population.

**Evidence.**

| Table | Distinct `walkerId` | Also in `walkers.csv` |
|---|---|---|
| `walkers.csv` | **730** | 730 |
| `walks.csv` | **1,129** | 355 |
| `demands.csv` | **959** | 308 |

- 63.0% of walk rows and 71.1% of demand rows belong to walkers absent from the roster.
- The union of all walker ids seen anywhere is **1,670**.
- **280 rostered walkers** have no walk and no demand at all.

This is a structural property of the extract, not a parsing error. `walks.xlsx`
ships with an extra sheet (`Sheet1`) whose header row reads
`730 | 1130 | Intersection`, with a first value of `355`. The same three numbers
reproduce exactly in the audit.

**Decision.** Index the Walker Basic Info Table on the 730-walker roster.

**Reasoning.** Six of the 21 required columns — `signupTime`, `lifetime`,
`averageLifetime`, `firstWalkAfterSignup`, `firstWalkInWeek`, `didDemandOrWalk` —
are undefined without `signuptime`, and only `walkers.csv` carries it. Building
the table on the 1,670-walker union would leave those columns null for 56% of
rows, which does not deliver the requested schema.

Off-roster activity is **not discarded**. Notebook 04 uses all 18,329 walks and
22,802 demands for market-level analysis, where signup date is irrelevant, and the
ML model in notebook 05 scores every eligible walker regardless of roster
membership.

**Impact if wrong.** If the intended population were the full union, the table
would have 1,670 rows with six mostly-empty columns. The scope is stated at the
top of every affected notebook so the reader can judge it.

**Corollary — this is a real finding, not missing data.** The 280 walkers with no
activity are exactly what `didDemandOrWalk = No` exists to capture: **38% of the
roster registered and never transacted.** That is an onboarding funnel result.

---

## 4 · Demand-derived metrics are computed only from 2020-07-01

**Claim.** The two activity tables cover different periods.

**Evidence.**

| Table | First | Last | Span |
|---|---|---|---|
| `walks` | 2019-01-03 | 2021-02-26 | 25.7 months |
| `demands` | **2020-07-01** | 2021-02-26 | 7.9 months |

Linking walks to bids via `walking_id == order_id`:

- Walks **inside** the demand window: **93.9%** match a bid.
- Walks **before** it: **0.4%** match.

**Decision.** `walksWithNoDemands` counts only walks on or after 2020-07-01. The
other demand columns are naturally bounded by the same window.

**Impact if wrong / if ignored.** Without the restriction the metric reports
**3,682** "walks with no demand" instead of **253** — 3,429 of them pure export
artefact. It would be measuring where the file was cut, not walker behaviour.

---

## 5 · Durations outside 5–240 minutes are nulled, not clipped

**Claim.** The supplied `duration` column is unusable and the derived replacement
is dirty.

**Evidence.**

- `walks.duration` is the constant **45.0 on all 18,329 rows**, although the
  column documentation describes it as `endtime - starttime`. It carries zero
  information.
- Deriving `endtime - checkintime` gives a plausible **median of 48.0 minutes**
  (48.5 once the validity window below is applied), but **1,345 rows are
  negative**, 1,084 exceed 4 hours, the minimum is −40,300 minutes and the maximum
  is 525,637 minutes (just under a year).
- The column documentation describes `checkintime` as the scheduled start time
  rather than an observed one, which explains the negatives.

**Decision.** Keep the constant as `duration_reported` for the audit trail. Derive
`duration_minutes` from the timestamps, and set values outside **5–240 minutes**
to `NaN`, flagged by `duration_valid`. **85.6%** of rows survive.

**Why nulled rather than clipped.** Clipping a 525,637-minute error to 240 minutes
invents a value and injects it into every mean, median and model that follows. A
null is honest about the fact that the true duration is unknown, and the
`duration_valid` flag keeps the affected count visible.

**Impact if wrong.** If the extreme values were genuine multi-day pet-sitting
services rather than errors, they belong in a separate service category. The
`WalkAndCare` type (100 walks) hints such a product exists, so this is worth
confirming with the team.

---

## 6 · Distances are valid within 0–20 km, and zeros are retained

**Evidence.** Median 1.68 km raw (1.67 km once the 20 km validity cap below is
applied), p99 12.9 km, maximum **9,147 km** — impossible for a 45-minute walk.
1,184 rows are exactly zero.

**Decision.** Null anything above 20 km (107 rows). **Keep the zeros.**

**Reasoning for keeping zeros.** A zero-distance walk is either a GPS failure or a
genuinely stationary service. Both are real, and 1,184 of them (6.5%) is a signal
about tracking reliability that deserves to stay visible rather than being quietly
removed.

---

## 7 · Gender and province casing variants are the same category

**Evidence.** `gender` arrives as `Male` (433), `Female` (271), `Other` (11),
`male` (4), `m` (4), `F` (3), `f` (3), `M` (1). `walker_province` contains both
`İstanbul` (729) and `izmir` (1).

**Decision.** Collapse to `Male` / `Female` / `Other`. `Other` is preserved as its
own category rather than folded into missing.

**The Turkish casing trap.** Turkish has two `i` letters: dotted `i`/`İ` and
dotless `ı`/`I`. Python's `"izmir".title()` returns `"Izmir"`, which never
reconciles with `"İzmir"`. The project uses a Turkish-aware title-caser
(`cleaning.tr_titlecase`) rather than the built-in.

---

## 8 · District names are harmonised across all three tables

**Claim.** The same district appears under multiple spellings, silently splitting
geographic aggregates.

**Evidence.**

| Column | Raw spellings | Real districts |
|---|---|---|
| `walks.district` | 47 | **23** |
| `demands.walkerdistrict` | 63 | **28** |
| `walkers.walker_district` | 41 | **26** |

Examples: `Kadıköy`/`Kadikoy`, `Beşiktaş`/`Besiktas`, `Şişli`/`Sisli`,
`Kâğıthane`/`Kağıthane`/`Kagithane` (three spellings, including a circumflex).

**Decision.** Build one canonical vocabulary from all three tables jointly. The
winner per fold key is the most frequent spelling, breaking ties toward the
accented form.

**Impact if ignored.** A plain `groupby("district")` splits Kadıköy across four
spellings and reports 8,584 walks instead of **8,607** for the single largest
market in the dataset. Every district-level finding in notebook 04 depends on this fix.

---

## 9 · Rating `(0.0, 0)` means *unrated*, not *rated zero*

**The single most dangerous trap in the dataset.**

**Evidence.** `walkerrateresponse` and `walkerdograteresponse` are strings encoding
`"(mean, response_count)"`. **9,615 of 22,802** demand rows have a count of `0`
with a placeholder mean of `0.0`.

**Decision.** Null the mean wherever the count is zero. Add "is this walker rated
at all" as its own feature.

**Impact if taken literally.** The mean rating across bids would read **2.86**
instead of **4.94** — understated by 2.08 stars — because 42% of bids would appear
to come from walkers rated 0/5 when in fact nobody has rated them yet. Every
rating-based comparison and any model using rating as a feature would be corrupted.

This assumption also produces a genuine finding: unrated walkers win **14.0%** of
bids against **32.0%** for walkers with 50+ ratings (notebook 04, Analysis 2).

---

## 10 · Coordinates outside Istanbul are failed GPS fixes

**Evidence.** `walkergeo` encodes `"(lat, lon)"`. 15 rows read `(6e-05, 4e-05)` —
effectively (0, 0), the classic GPS "null island".

**Decision.** Null coordinates outside the Istanbul bounding box
(lat 40.7–41.4, lon 27.9–29.6). Null the coordinates only; the rest of the bid row
stays valid.

---

## 11 · `walks.walking_id == demands.order_id` links a bid to its walk

**Claim.** `demands` is a bidding log, and this pair is the only viable join.

**Evidence.**

- One `order_id` appears on up to **277** rows with different `walkerid`s; 57% of
  orders have exactly one bid. This is a bidding structure, not an order table.
- The platform's walker documentation describes the same mechanism: walkers filter
  the pool of open requests by district and submit a match request.
- Within the demand window, **93.9%** of walks match an order on this key. No
  other column pair comes close.
- `matchingid` is unique per bid row (22,802 distinct) and joins to nothing.

**Decision.** A bid is **won** when `walking_id == order_id` **and** the
`walker_id`s match. Matching on the order alone measures market fill rate, not
individual success — the two differ substantially (36.6% vs 18.7%).

---

## 12 · The cohort table covers all walks, not just the roster

**Claim.** The Walker Basic Cohort Table has a different natural scope from the
Walker Basic Info Table.

**Reasoning.** The problem statement frames this output as cohort information
about walk services — the unit is the **service**, and none of the four labels
requires `signuptime`. Every label derives from gaps between consecutive walks.

**Decision.** Label all **18,329** walks by all **1,129** walkers. Restricting to
the 355 roster walkers would discard 63% of services for no methodological gain.

**Note the deliberate scope difference from Assumption 3.** The two outputs use
different populations because they answer different questions. This is stated at
the top of notebook 03 rather than left for the reader to discover.

---

## Ambiguities resolved by interpretation

### `Retained` in the cohort spec points forward

The problem statement defines `Retained` as a service completed within 30 days
that is not labelled as another tag above. Read literally, "in 30 days" is
forward-looking,
which would make a label depend on the future and leave every walker's final
service unlabelled.

**Read as:** a backward-looking gap of under 30 days from the previous service.
This makes the four labels a genuine partition — asserted in notebook 03 and
covered by 21 unit tests in [`tests/test_cohort.py`](../tests/test_cohort.py).

### Boundary conventions for the cohort gaps

The spec says *"more than 60 days"* for Lost and *"in 30-60 days"* for Passive,
which leaves the exact boundaries open. Applied consistently as:

- gap ≥ 60 days → **Return From Lost**
- 30 ≤ gap < 60 → **Return From Passive**
- gap < 30 → **Retained**

The First-Service window is inclusive of day 30.

### `averageWalk` vs `averageLifetime` use different denominators

Both compare a walker to the population mean, but:

- **`averageWalk`** uses all 730 walkers. A walker with zero walks genuinely did
  fewer than average.
- **`averageLifetime`** uses only the 355 with a defined lifetime. A walker who
  never walked has no lifetime, so cannot be above or below a mean; they get `NA`.

Filling the 375 missing lifetimes with `0` would drag the mean from 102.2 to 49.7
days and flip the tag for walkers near the boundary.

### `weeklyAverageDemandCount` divides by active weeks

The metric definition is explicit that the denominator covers weeks in which the
walker made bids, so it is the number of distinct ISO weeks containing at least
one bid, not calendar weeks since signup.

---

## Data quality issues found but not "fixed"

Recorded because they affect interpretation, but left as-is:

| Issue | Count | Why left alone |
|---|---|---|
| Walkers whose first walk precedes signup | 2 | Too few to matter; likely staff test accounts |
| `neighborhood` null in walks | 73.9% | Too sparse to impute; district is used instead |
| `ispreferred` null | 14.1% | Treated as "not preferred"; the 1s are the signal |
| Trailing data-less `<row>` elements in the workbooks | 269 / 2 / 2 | Each carries only style-bearing, value-less cells, so pandas materialises nothing; noted in the audit only |
| `MgWalk` service type | 2 rows | Undocumented; too rare to analyse |
| Walks by walkers not in the roster | 11,556 | Excluded from the Basic Info Table, used everywhere else |
