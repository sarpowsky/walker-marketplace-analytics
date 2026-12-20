# Data Dictionary

Source columns as delivered, and the derived columns the pipeline adds.
Null rates and cardinalities are measured on the real (non-empty) rows.
Distinct counts are taken after parsing and Turkish-aware case normalisation,
so they can sit slightly below the raw string counts (e.g. `checkintime`:
11,678 raw strings encode 11,656 distinct timestamps); the district rows, which
quote raw spelling counts explicitly, are the exception.

Columns are renamed to `snake_case` on load ([`src/walker_analytics/io.py`](../src/walker_analytics/io.py))
so that `walker_district` (walkers) and `walkerdistrict` (demands) become the same
name and can be joined.

The logical table names are `walkers.csv`, `walks.csv` and `demands.csv`.
**The files are delivered as `.xlsx`**, and the loaders read the workbooks (or
CSV copies produced by the optional exporter). The raw extracts are proprietary
and are not included in this repository; set `WALKER_DATA_DIR` to a local copy
when running the pipeline. The `.csv` names are logical names kept for
consistency across the documentation.

---

## `walkers.csv` — 730 rows

The walker roster. **The only table carrying `signuptime`**, which is why it
anchors the Walker Basic Info Table.

| Column | Renamed | Type | Nulls | Distinct | Notes |
|---|---|---|---|---|---|
| `id` | `walker_id` | uuid | 0 | 730 | Primary key; no duplicates |
| `gender` | `gender` | category | 0 | **8 → 3** | `Male/male/M/m`, `Female/F/f`, `Other` |
| `signuptime` | `signup_time` | datetime | 0 | 730 | 2019-01-02 → 2021-02-26; 8 formats |
| `walker_province` | `walker_province` | category | 0 | 2 | `İstanbul` (729), `İzmir` (1) — delivered as `izmir`, recased by the Turkish title-caser |
| `walker_district` | `walker_district` | category | 0 | **41 → 26** | Accented + ASCII-folded duplicates |
| `walker_neighborhood` | `walker_neighborhood` | category | 46.7% | 200 | Too sparse to use |

---

## `walks.csv` — 18,329 rows

Completed walk services. References **1,129** distinct walkers, only 355 of whom
are in the roster.

| Column | Renamed | Type | Nulls | Distinct | Notes |
|---|---|---|---|---|---|
| `walkid` | `walk_id` | uuid | 0 | 18,329 | Primary key |
| `walkingid` | `walking_id` | uuid | 0 | 8,433 | **Order id.** Joins to `demands.order_id` |
| `walkerid` | `walker_id` | uuid | 0 | 1,129 | Only 355 in the roster |
| `ownerid` | `owner_id` | uuid | 0 | 1,087 | |
| `dogid` | `dog_id` | uuid | 0 | 1,134 | |
| `walkingtype` | `walking_type` | category | 0 | 5 | Customize 50%, Planned 24%, Package 16%, AdHoc 10%, WalkAndCare 0.5% |
| `duration` | `duration_reported` | float | 0 | **1** | ⚠️ Constant `45.0` — **carries no information** |
| `checkintime` | `checkin_time` | datetime | 0 | 11,656 | **Scheduled** start, not observed |
| `endtime` | `end_time` | datetime | 0 | 18,323 | ⚠️ Undocumented in the input schema |
| `distance` | `distance_km` | float | 0 | 17,142 | Max 9,147 km; 1,184 zeros |
| `district` | `district` | category | 0 | **47 → 23** | Accented + folded duplicates |
| `neighborhood` | `neighborhood` | category | 73.9% | 156 | Too sparse to use |

### Derived on `walks`

| Column | Definition |
|---|---|
| `duration_minutes_raw` | `end_time − checkin_time` in minutes. 1,345 negative, max 525,637 |
| `duration_minutes` | As above, nulled outside 5–240 min. **85.6% valid** |
| `duration_valid` | Bool flag for the above |
| `distance_km` | Nulled above 20 km (107 rows) |
| `distance_valid` | Bool flag |
| `walk_date` | `checkin_time` normalised to midnight |
| `year_month` | `YYYY-MM` period string |

### Extra sheets in `walks.xlsx`

| Sheet | Contents |
|---|---|
| `walks` | The data |
| `unique` | 18,329 walker ids — leftover working |
| `Sheet1` | **Working sheet in the workbook**: `730 \| 1130 \| Intersection` = `355` |

---

## `demands.csv` — 22,802 rows

**A bidding log, not an order table.** One `order_id` appears on up to 277 rows
with different walkers — each row is one walker requesting one order.

Coverage is **2020-07-01 → 2021-02-26 only**, 8 months against the walks table's 26.

| Column | Renamed | Type | Nulls | Distinct | Notes |
|---|---|---|---|---|---|
| `orderid` | `order_id` | uuid | 0 | 11,891 | **Not unique** — the bid target. Joins to `walks.walking_id` |
| `matchingid` | `matching_id` | uuid | 0 | 22,802 | ⚠️ Undocumented. Unique per bid; joins to nothing |
| `walkerid` | `walker_id` | uuid | 0 | 959 | Only 308 in the roster |
| `demandtime` | `demand_time` | datetime | 0 | 22,679 | The bid timestamp |
| `dogid` | `dog_id` | uuid | 0 | 943 | |
| `ownerid` | `owner_id` | uuid | 0 | 892 | |
| `servicetype` | `service_type` | category | 0 | 5 | Planned 61%, AdHoc 21%, Customize 15%, Package 3%, MgWalk 2 rows |
| `finishedservicecount` | `finished_service_count` | int | 0 | 1,003 | Walker's career services **at bid time** — leak-free experience proxy |
| `finishedservicecountbydogid` | `finished_service_count_by_dog` | int | 0 | 288 | Prior services for this specific dog |
| `ispreferred` | `is_preferred` | bool | 14.1% | 2 | ⚠️ Undocumented. **Strongest win predictor**; 360 ones |
| `walkerdistrict` | `walker_district` | category | 0 | **63 → 28** | Accented + folded duplicates |
| `walkerneighborhood` | `walker_neighborhood` | category | 14.8% | 269 | |
| `walkergeo` | `walker_geo` | tuple str | 0 | 916 | `"(lat, lon)"`; 15 null-island |
| `walkergroup` | `walker_group` | category | 0 | 4 | TypeC 60%, TypeB 34%, TypeA 6%, Deactivated 126 |
| `walkerrateresponse` | `walker_rate_response` | tuple str | 0 | 237 | `"(mean, count)"` |
| `walkerdograteresponse` | `walker_dog_rate_response` | tuple str | 0 | 52 | `"(mean, count)"` for this dog |

### Derived on `demands`

| Column | Definition |
|---|---|
| `walker_rating_mean` | Parsed from the tuple. **`NaN` when count = 0** (9,615 rows) |
| `walker_rating_count` | Parsed count |
| `walker_dog_rating_mean` / `_count` | Same for the dog-specific rating (21,331 unrated) |
| `lat`, `lon` | Parsed from `walker_geo`, nulled outside Istanbul |
| `demand_date`, `year_month` | Date parts |

### Added by `eda.attach_bid_outcomes()`

| Column | Definition |
|---|---|
| `won` | This walker performed a walk under this order |
| `order_filled` | *Someone* performed a walk under this order |
| `n_bids_on_order` | Competing bids on the same order |
| `is_rated` | `walker_rating_count > 0` |

---

## `walkergroup` — a hypothesis, not a fact

`TypeA` / `TypeB` / `TypeC` / `Deactivated` is undocumented in the input schema.

The three lettered types plausibly encode an onboarding or capability tier,
with `Deactivated` marking accounts no longer active. No authoritative mapping is
available in the extract, so this stays a hypothesis to confirm with the team.
The observed win rates (TypeC 21.3%, TypeA 16.7%, TypeB 14.6%) do not follow an
obvious A > B > C ordering, so whatever the grouping means, it is not a simple
seniority ladder.

---

## Output tables

| File | Rows | Contents |
|---|---|---|
| `data/processed/walker_basic_info.csv` | 730 | Walker Basic Info Table — 21 specified columns. Generated locally; contains walker identifiers, not committed |
| `data/processed/walker_cohort_table.csv` | 26 | Walker Basic Cohort Table — monthly cohort counts. Fully aggregate; committed |
| `data/processed/walk_cohort_labels.csv` | 18,329 | Per-service cohort label. Generated locally; contains walker identifiers, not committed |
| `data/processed/walker_segments.csv` | 450 | Segment per walker. Generated locally; contains walker identifiers, not committed |

---

## Join map

```
walkers.walker_id  ──1:N──>  walks.walker_id      (only 355 of 1,129 match)
walkers.walker_id  ──1:N──>  demands.walker_id    (only 308 of 959 match)

walks.walking_id   <──N:M──> demands.order_id     (the bid -> walk link)
                                                   93.9% match inside the
                                                   demand window, 0.4% before

walks.walking_id   ──1:N──>  walks.walk_id        (1.0 for Planned/AdHoc,
                                                   5.4 Customize, 6.7 Package)
```
