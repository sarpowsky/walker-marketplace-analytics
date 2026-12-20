# Walker Marketplace Analytics

End-to-end **data analysis and data science** on a two-sided dog-walking
marketplace in Istanbul: three operational tables, 26 months, 41,861 rows — from
data auditing and statistical inference to unsupervised segmentation and a
leakage-controlled churn model.

**Sarp Can Karaman**

---

## What this project demonstrates

| Skill area | What the work shows | Where to look |
|---|---|---|
| **Data auditing & defensive cleaning** | Found and handled six traps that silently change the answer: mismatched populations, a constant `duration` column, `"(0.0, 0)"` ratings that mean *unrated*, an 18-month coverage gap, 47 district spellings for 23 real places, and a bidding log masquerading as an order table | [Notebook 01](notebooks/01_data_audit_and_assumptions.ipynb), [docs/01](docs/01-assumptions-and-adjustments.md) |
| **Statistical analysis & inference** | Distinguished selection from skill with a Cochran–Armitage trend test, stratified comparisons, survival-style churn analysis, Poisson confidence intervals for district crowding, and explicit caveats where an effect is composition rather than causation | [Notebook 04](notebooks/04_service_behaviour_eda.ipynb) |
| **Exploratory analysis & communication** | Eight structured analyses (question → expectation → method → finding → action), 17 figures, and a self-contained executive summary page | [Notebook 04](notebooks/04_service_behaviour_eda.ipynb), [executive summary](reports/executive-summary.html) |
| **Unsupervised machine learning** | K-Means on log-transformed and standardised behavioural features; `k=4` chosen across four internal validity indices; validated with chance-corrected subsample ARI stability, a Ward-linkage cross-check, and a sensitivity analysis on the largest scope decision | [Notebook 05 Part A](notebooks/05_segmentation_and_ml.ipynb), [docs/06](docs/06-segmentation-method.md) |
| **Supervised ML & leakage control** | Leakage-free 30-day passivity model with stratified cross-validation, ROC-AUC / PR-AUC / Brier comparison, permutation importance, operating-threshold trade-offs, rolling-origin checks and a model card — including the honest negative result that one recency feature beats the 17-feature model | [Notebook 05 Part B](notebooks/05_segmentation_and_ml.ipynb), [docs/07](docs/07-ml-model-card.md) |
| **Reproducible engineering** | Reusable `src/walker_analytics/` package, 91 unit tests, parameterised cleaning rules in one config, CI and a synthetic-data smoke pipeline | [`src/`](src/walker_analytics/), [`tests/`](tests/), [CI](.github/workflows/ci.yml) |
| **Production thinking** | A written serverless refresh design on GCP (Cloud Scheduler → Pub/Sub → Cloud Function → BigQuery) with reconciliation gates and explicit limits | [docs/08](docs/08-serverless-architecture.md), [`serverless/`](serverless/) |
| **Privacy-conscious release** | Raw data contains personal identifiers and approximate coordinates, so the public repository ships no raw records; notebooks were scrubbed of identifiers and coordinates, and the only committed derived table is fully aggregate | [docs/03](docs/03-development-workflow.md), [Data availability](#data-availability) |

The method is treated as part of the result: every judgement call is written down
as **claim → evidence → decision → impact if wrong** in [`docs/`](docs/), and
every number in prose comes from an executed notebook cell.

---

## Headline findings

**1 · There is a cold-start trap, and it is the most expensive thing in the data.**

**343 of 959 bidding walkers never won a single bid.** Their median bidding
lifespan is **one day** — a couple of bids, both lost, never seen again. Only
21.3% were still active at the end, against 39.8% of walkers who won at least
once. From the roster side the same leak reads **280 of 730 walkers (38%) never
walked and never bid at all**.

There is no learning curve to escape through: win rate moves only **13.8% → 18.8%**
across a walker's first ten bids, so the large rating-volume effect is
**selection, not skill**. Unsupervised clustering then rediscovered the same group
without being told to look for it — 95 *Never-Started Bidders* with zero walks and
zero wins.

**2 · Liquidity is local, and badly balanced.**

A walker in **Kağıthane** faces **9.2 bids per completed walk**; in **Beşiktaş** it
is **0.4** — a **14–24× range** depending on whether walks are restricted to the
eight months in which bids exist (the full-history 24× carries a 95% CI of 19–30;
the crowded districts have small walk counts). Kadıköy alone is **8,607 walks,
47% of the dataset**, at 39.5 walks per active walker. On either reading, a new
walker's odds of ever winning a first bid depend heavily on which district they
signed up in.

**3 · Bid depth predicts fulfilment, and it is observable before an order fails.**

Fill rate climbs **33.7% → 65.3%** as bids per order rise from 1 to 10+. **57% of
orders attract exactly one bid** — precisely the orders least likely to be served.

**4 · The strongest lever in the dataset is undocumented.**

`ispreferred` nearly triples the win rate — **51.4% vs 18.2%** — and appears on only
360 of 22,802 bids. It is not in the input schema's parameter list.

**5 · The model's honest headline is negative.**

A single feature, days since last activity, scores **ROC-AUC 0.861** and beats the
17-feature logistic regression at **0.855**. The deployable artefact is therefore a
rule, not a model — no serving infrastructure, no retraining, same performance.
Reported as a negative result rather than dressed up.

**6 · COVID-19 is the clearest signal in the series.**

First services fell **435 → 8** between February and May 2020, a 98% collapse in
acquisition, while the existing base kept working. Return-From-Lost then spiked to
**144** in June — the highest reactivation month in the entire dataset.

| ![Cold start](reports/figures/04_cold_start_churn.png) | ![District balance](reports/figures/04_district_balance.png) |
|---|---|

---

## The five outputs

| # | Output | Notebook | Output table | Method notes |
|---|---|---|---|---|
| 1 | **Walker Basic Info Table** — 21 columns, 730 walkers | [02_walker_basic_info_table](notebooks/02_walker_basic_info_table.ipynb) | `walker_basic_info.csv` *(generated locally)* | [04-metric-definitions](docs/04-metric-definitions.md) |
| 2 | **Walker Basic Cohort Table** — 4 labels × 26 months | [03_cohort_analysis](notebooks/03_cohort_analysis.ipynb) | [`walker_cohort_table.csv`](data/processed/walker_cohort_table.csv) *(committed)*, `walk_cohort_labels.csv` *(local)* | [05-cohort-logic](docs/05-cohort-logic.md) |
| 3 | **Service behaviour analysis** — 8 analyses | [04_service_behaviour_eda](notebooks/04_service_behaviour_eda.ipynb) | 7 figures | — |
| 4 | **Walker segmentation** — k=4 on 450 walkers | [05_segmentation_and_ml](notebooks/05_segmentation_and_ml.ipynb) Part A | `walker_segments.csv` *(generated locally)* | [06-segmentation-method](docs/06-segmentation-method.md) |
| 5 | **30-day passivity model** — cutoff 2021-01-27 | [05_segmentation_and_ml](notebooks/05_segmentation_and_ml.ipynb) Part B | risk scores | [07-ml-model-card](docs/07-ml-model-card.md) |

Notebook [01_data_audit_and_assumptions](notebooks/01_data_audit_and_assumptions.ipynb)
comes first and underpins all five: it profiles every column, finds the traps and
fixes the reference dates.

For a non-technical read of the same work — findings, four recommendations, and
the measurement that settles each — open
[`reports/executive-summary.html`](reports/executive-summary.html) in a browser.

---

## The data, and what is wrong with it

| File | Rows | Distinct walkers | Coverage |
|---|---|---|---|
| `data/raw/walkers.xlsx` | 730 | 730 | signups 2019-01-02 → 2021-02-26 |
| `data/raw/walks.xlsx` | 18,329 | 1,129 | 2019-01-03 → 2021-02-26 |
| `data/raw/demands.xlsx` | 22,802 | 959 | **2020-07-01** → 2021-02-26 |

Six traps that change the answer if missed. All are evidenced in notebook 01 and
defended in [01-assumptions-and-adjustments](docs/01-assumptions-and-adjustments.md):

| # | Trap | Taken at face value | Correct |
|---|---|---|---|
| 1 | The three tables describe **different populations** — only **355** walkers overlap | a table with 56% empty columns | roster-scoped table, off-roster activity used everywhere else |
| 2 | `duration` is the **constant 45.0** on all rows, despite being documented as `endtime − starttime` | zero variance to analyse | derived from timestamps; median 48.5 min, 85.6% valid |
| 3 | Ratings are `"(mean, count)"` strings and **`(0.0, 0)` means unrated** | mean rating **2.86** | mean rating **4.94** |
| 4 | `demands` starts 18 months after `walks` | `walksWithNoDemands` = **3,682** | **253** |
| 5 | Districts carry **47 / 63 / 41 spellings** for 23 / 28 / 26 real places | Kadıköy split four ways | 8,607 walks in one row |
| 6 | `demands` is a **bidding log**, not an order table — one order draws up to **277** bids | wrong join, wrong denominators | join `walking_id == order_id` **and** walker |

The roster/activity mismatch in trap 1 is independently confirmed by an extra
sheet in `walks.xlsx`, whose header records the same intersection count (`355`).

---

## Repository structure

```
├── notebooks/              01 audit · 02 info table · 03 cohort · 04 EDA · 05 segmentation + ML
│                           executed, with outputs committed
├── src/walker_analytics/   all analysis logic — importable, tested, reused by the Cloud Function
│   ├── config.py             every threshold and reference date, in one place
│   ├── io.py                 workbook loading and column renaming
│   ├── datetime_utils.py     8 datetime formats, parsed strictly
│   ├── cleaning.py           Turkish casing, district folding, rating tuples, validity windows
│   ├── walker_info.py        Basic Info Table + reconciliation
│   ├── cohort.py             Cohort Table — the sticky-window state machine
│   ├── eda.py                bid outcomes, liquidity, cold-start curves
│   ├── segmentation.py       walker segmentation
│   ├── ml.py                 passivity model — leakage-controlled features
│   └── viz.py                shared matplotlib styling
├── scripts/                 synthetic-data generator for demos and CI
├── tests/                   91 tests — cohort boundaries, cleaning, bid outcomes, leakage
├── docs/                    one document per decision area (see below)
├── data/processed/          only walker_cohort_table.csv is committed; per-walker
│                            outputs are generated locally and gitignored
├── reports/                 executive-summary.html + 17 figures
├── serverless/              GCP Cloud Function for a scheduled refresh
└── .github/workflows/       CI: unit tests + synthetic pipeline smoke check
```

---

## Documentation

| Document | What it covers |
|---|---|
| [00 · Problem statement](docs/00-problem-statement.md) | The marketplace context, five objectives and method principles |
| [01 · Assumptions and adjustments](docs/01-assumptions-and-adjustments.md) | **Start here.** 12 assumptions as claim → evidence → decision → impact if wrong |
| [02 · Data dictionary](docs/02-data-dictionary.md) | Every source and derived column, with null rates and cardinalities |
| [03 · Development workflow](docs/03-development-workflow.md) | Commit conventions, tests/CI, notebooks and data-handling rules |
| [04 · Metric definitions](docs/04-metric-definitions.md) | Exact definition of all 21 Basic Info Table columns |
| [05 · Cohort logic](docs/05-cohort-logic.md) | The four labels, the sticky window, boundary conventions |
| [06 · Segmentation method](docs/06-segmentation-method.md) | Features, k selection, validation, segment profiles and actions |
| [07 · ML model card](docs/07-ml-model-card.md) | Leakage control, results, operating point, limitations, fairness |
| [08 · Serverless architecture](docs/08-serverless-architecture.md) | Scheduled refresh on GCP, and when the design stops being right |

---

## Data availability

The raw extracts are **proprietary and contain personal information** (account
identifiers, approximate location coordinates and demographic fields), so they
are not included in this repository and never enter its git history.

What is included:

- **Executed notebooks** with outputs committed, scrubbed of identifiers and raw
  coordinates.
- **`data/processed/walker_cohort_table.csv`**, a fully aggregate monthly count
  table (26 rows, no walker-level records).
- **The synthetic data generator**, which writes three schema-compatible
  `.xlsx` workbooks with dummy IDs and generic placeholder coordinates.

The per-walker output tables (`walker_basic_info.csv`, `walk_cohort_labels.csv`,
`walker_segments.csv`) are regenerated locally by the notebooks and are excluded
from git because they contain account identifiers.

---

## How to run

Requires Python 3.12+.

```bash
git clone <repo-url> && cd walker-marketplace-analytics
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install -e .
```

Run the tests:

```bash
pytest tests/ -v              # 91 tests
```

### Exercise the pipeline on synthetic data

The synthetic generator reproduces the input schema and several of the traps
(mixed datetime formats, constant `duration`, `"(0.0, 0)"` rating strings, a
bidding log, folded district spellings, a bad GPS fix):

```bash
python scripts/make_synthetic_data.py --out data/raw
export WALKER_DATA_DIR="$PWD/data/raw"
python - <<'PY'
from walker_analytics import cleaning, walker_info, cohort

walkers, walks, demands = cleaning.load_clean_all()
info = walker_info.build_walker_basic_info(walkers, walks, demands)
table = cohort.build_cohort_table(walks)
print(info.shape, table.shape)
print(walker_info.reconciliation(info))
print(cohort.reconciliation(walks, cohort.label_services(walks), table))
PY
```

Synthetic data is small and artificial, so its numbers will **not** match the
reported findings, and the committed notebooks' reference-snapshot assertions
are tied to the original extract.

### Reproduce the notebooks on the real extracts

Place the source workbooks (or CSV copies) in a local directory and point
`WALKER_DATA_DIR` at it:

```bash
export WALKER_DATA_DIR=/path/to/extracts
jupyter lab                    # then run notebooks 01 → 05 in order
```

Or execute them headlessly:

```bash
for nb in notebooks/*.ipynb; do
  jupyter nbconvert --to notebook --execute --inplace "$nb"
done
```

**Every cleaning threshold, business-rule window and reference date lives in
[`src/walker_analytics/config.py`](src/walker_analytics/config.py)** — change an
assumption there and the whole project re-runs under it.

---

## Notes on method

- **Notebooks are thin.** Logic lives in `src/walker_analytics/` so it can be
  tested, reused by the serverless function, and reviewed as a small diff rather
  than a notebook blob.
- **Every number in prose comes from an executed cell.** Nothing was written from
  memory.
- **Negative results are reported.** One hypothesis — that new walkers also lose
  the high-value recurring orders, compounding the cold-start penalty — was
  tested, failed, and is written up as a failure in notebook 04. The ML result was
  likewise reported against the model's own headline.
- **Nulls beat invented values.** Durations outside 5–240 minutes are nulled
  rather than clipped, because clipping a 525,637-minute error to 240 injects a
  fabricated number into every statistic downstream.
- **Two outputs deliberately use different populations**, because they answer
  different questions. It is stated at the top of each notebook rather than left
  to be discovered.

---

## License

Code is released under the [MIT License](LICENSE). Data files are not included
under the license; see [Data availability](#data-availability).
