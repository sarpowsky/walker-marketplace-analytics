# Serverless Architecture — Scheduled Table Refresh (GCP)

The notebooks produce the two derived tables once. This is what a productionised
version — recomputed on a schedule, without an analyst in the loop — would look
like.

Code: [`serverless/main.py`](../serverless/main.py).

## The problem it solves

The Walker Basic Info and Cohort tables are the kind of thing several teams would
want daily — ops for churn watch, growth for acquisition, finance for supply
planning. Recomputing them by hand in a notebook does not scale past one analyst.

The workload has a distinctive shape:

- **Runs once a day**, taking a couple of minutes.
- **Small data** — 42k rows, comfortably in memory.
- **Idle 99.8% of the time.**

That is a poor fit for a always-on VM or a Composer/Airflow cluster, and a good
fit for a function that bills only while it runs.

## Design

```
┌──────────────────┐
│ Cloud Scheduler  │  cron: 0 4 * * *  (Europe/Istanbul)
└────────┬─────────┘
         │ publishes
         ▼
┌──────────────────┐
│  Pub/Sub topic   │  walker-analytics-refresh
└────────┬─────────┘
         │ triggers
         ▼
┌─────────────────────────────────────────┐
│  Cloud Function (2nd gen), python312     │
│  refresh_walker_analytics                │
│  1Gi memory · 540s timeout               │
│                                          │
│  1. read raw CSVs        ── Cloud Storage│
│  2. clean + build tables ── walker_analytics │
│  3. reconcile (abort on failure)         │
│  4. load                 ── BigQuery     │
└────────┬─────────────────────────────────┘
         │ WRITE_TRUNCATE
         ▼
┌──────────────────┐      ┌──────────────────┐
│    BigQuery      │─────▶│  Looker Studio   │
│ walker_analytics │      │    dashboards    │
└──────────────────┘      └──────────────────┘
```

## Why each component

**Cloud Scheduler → Pub/Sub → Function**, rather than Scheduler hitting an HTTP
endpoint directly. Pub/Sub decouples the trigger from the worker: it retries on
failure, and a second consumer (an alerting job, say) can subscribe later without
touching the schedule. 04:00 Istanbul time puts the run after the previous day is
fully closed and before anyone opens a dashboard.

**Cloud Functions 2nd gen** rather than 1st gen — it runs on Cloud Run underneath,
which brings a 60-minute ceiling, concurrency, and larger memory. The function is
configured at 540s because that is ample here and a short timeout surfaces a hung
job quickly.

**Cloud Storage as the landing zone.** Raw extracts drop in as CSV; the function
reads them. Object versioning gives a free audit trail of exactly which input
produced which output.

**BigQuery as the sink** with `WRITE_TRUNCATE`. These are derived tables rebuilt
from full history every night, so appending would duplicate. Every row is stamped
with `_refreshed_at` so a dashboard can show its own freshness.

**Reusing the `walker_analytics` package** rather than reimplementing the logic in the
function. This is the important design decision: the cohort state machine and every
cleaning threshold have exactly one definition, so the scheduled table and the
notebook table cannot drift apart. A second implementation would be guaranteed to
diverge within months.

## Failing loudly

```python
recon = walker_info.reconciliation(info)
blocking = recon[recon["check"].isin(walker_info.STRUCTURAL_CHECKS)]
if not blocking["pass"].all():
    raise RuntimeError(f"reconciliation failed, refusing to publish: {failures}")
```

A scheduled job that quietly writes wrong numbers is worse than one that pages
someone — the wrong numbers get into a deck before anybody notices. The function
runs the same reconciliation the notebook does. The raised exception surfaces in
Cloud Logging and can drive an alerting policy.

**But only the schema-invariant checks may block publication.** The six checks split
into two kinds, and conflating them is a real availability bug rather than a
theoretical one:

| Check | Kind | Blocks publication |
|---|---|---|
| Index is unique | structural | ✅ |
| `activityTag` within {Active, NotActive} | structural | ✅ |
| No walks ⇒ no `firstWalkTime` | structural | ✅ |
| Row count == 730 | snapshot | ⚠️ logged |
| `didDemandOrWalk == 'No'` == 280 | snapshot | ⚠️ logged |
| Walkers with ≥ 1 walk == 355 | snapshot | ⚠️ logged |

The bottom three compare against `config.EXPECTED`, which encodes the shape of the
February 2021 extract. They are exactly what you want in the notebook — a drift
alarm that fires if the input silently changes underneath a fixed analysis. In a
nightly refresh they are the opposite: **one new signup makes the row count 731 and
the job would fail permanently from that day on.** So the scheduled path logs them
as a drift warning and publishes, while the three checks that must hold for any
extract still abort the run.

## When this design stops being right

Being explicit about the limits matters more than the diagram:

| Trigger | Move to |
|---|---|
| Runtime > ~10 min or memory > 4 Gi | **Cloud Run Job** — same container model, no function ceiling |
| Data outgrows memory | Push the aggregation into **BigQuery SQL**; the function orchestrates rather than computes |
| Multiple interdependent steps, backfills, retries per task | **Cloud Composer** (Airflow) — a DAG earns its overhead once there are real dependencies |
| Freshness needed in minutes | Streaming ingestion; a nightly batch is the wrong shape entirely |

At a much larger scale the walker-level aggregates would likely still fit this
pattern, but the walk-level tables would not. The natural evolution is to keep the function as the orchestrator and move the
heavy aggregation into BigQuery SQL.

## Cost

At one daily run of ~2 minutes at 1 GiB:

| Item | Monthly |
|---|---|
| Cloud Functions | ~30 invocations, well inside the free tier |
| Cloud Scheduler | 1 job — free (3 free per account) |
| Pub/Sub | negligible volume — free tier |
| Cloud Storage | a few MB — pennies |
| BigQuery storage | < 100 MB — pennies |

Effectively **near zero**, which is the actual argument for serverless on a
workload this shape: an equivalent `e2-micro` running 24/7 to do two minutes of
work costs more and needs patching.

## What is missing before this is production-ready

Stated rather than glossed over — this is a sketch, not a deployed system:

1. **No IaC.** Should be Terraform, not `gcloud` commands in a docstring.
2. **No dead-letter topic** on the Pub/Sub subscription.
3. **No alerting policy** wired to the reconciliation failure.
4. **Service account permissions** need scoping to `storage.objectViewer` +
   `bigquery.dataEditor` on the one dataset, not project-wide roles.
5. **No schema contract** on the input CSVs — a renamed source column would fail
   at runtime rather than at validation. The column *mapping* is at least shared
   rather than restated: the function renames with `io.WALKER_RENAMES` /
   `WALK_RENAMES` / `DEMAND_RENAMES`, the same maps the notebooks load through, so
   the raw-to-snake_case contract has one definition.
6. **Dependency skew.** `serverless/requirements.txt` pins pandas 2.2 / numpy
   1.26 while the package is developed and tested against pandas 3.0.5 / numpy
   2.5.1 — a major version apart on both. Reusing the package only prevents drift
   if both sides run it on the same major versions, so these pins should be
   raised to match `requirements.txt` before anything is deployed. (scikit-learn
   is deliberately absent: the function builds only the two derived tables, so it
   imports `cleaning`, `cohort` and `walker_info` and never `ml` or
   `segmentation`. That keeps the deployment small, but it does mean the import
   graph — not just the pins — has to stay that way.) Nothing in `serverless/`
   supplies the `walker_analytics` package either — the deployment needs the repo root as
   its build context, or `walker_analytics` published to a private index.
7. **Untested end to end.** The pure logic is covered by the existing suite, but the
   GCS and BigQuery calls have no integration test against emulators, and the
   handler itself has never been executed against a real bucket.
8. **The reference date is frozen.** Every recency-anchored column
   (`activityTag`, `lastMonthWalks`, `last30DaysDemandCount`) is computed against
   `config.TODAY`, fixed at 2021-02-26 because the reference extract is
   historical. A real refresh must derive the reference date from the extract
   (the latest event timestamp) or from the run clock before any of those
   columns mean anything on new data.

   **This one is invisible to the publish gate**, which is worth stating plainly.
   Shift `TODAY` forward a year and every walker reads `NotActive`,
   `lastMonthWalks` is zero for all 730 — and all three structural checks still
   pass, because `NotActive` is a valid value and the table's shape is perfect.
   The gate catches structurally broken output; this is structurally perfect
   output with wrong numbers in it. Those need different controls, and only the
   first is built. The second is a relative check — today's Active count within
   x% of yesterday's — which is the same shape of fix the row-count case needs.
9. **`autodetect=True` on the BigQuery load.** The schema is inferred fresh on
   every run and `WRITE_TRUNCATE` replaces the schema along with the rows, so a
   column that happens to be entirely null one night can come back with a
   different type. That breaks a downstream dashboard rather than the job, which
   is the wrong place for it to surface. Passing an explicit `schema=` on the
   `LoadJobConfig` fixes it and doubles as the input schema contract item 5 says
   is missing.

## AWS equivalent

For reference, since the mapping is close: EventBridge Scheduler → SNS/SQS →
Lambda (container image rather than a zip — pandas, numpy and pyarrow together sit
close enough to Lambda's 250 MB unzipped limit that a layer is fragile) → S3 →
Athena/Redshift. Lambda's hard 15-minute ceiling is tighter than Cloud Run's 60
minutes, which is the main practical difference for a job like this.
