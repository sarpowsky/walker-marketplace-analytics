"""Google Cloud Function (2nd gen) that refreshes the walker analytics tables.

Triggered by Cloud Scheduler via Pub/Sub. Reads the three source extracts from
Cloud Storage, runs the same ``walker_analytics`` package the notebooks use, and writes the
Walker Basic Info and Walker Cohort tables into BigQuery.

The point of reusing the package rather than re-implementing the logic is that
the scheduled table and the notebook table cannot drift apart -- the cohort state
machine and every cleaning threshold have exactly one definition.

Deploy
------
    gcloud functions deploy refresh-walker-analytics \
        --gen2 \
        --runtime=python312 \
        --region=europe-west1 \
        --source=. \
        --entry-point=refresh_walker_analytics \
        --trigger-topic=walker-analytics-refresh \
        --memory=1Gi \
        --timeout=540s \
        --set-env-vars=GCS_BUCKET=walker-analytics,BQ_DATASET=walker_analytics

    gcloud scheduler jobs create pubsub daily-walker-refresh \
        --location=europe-west1 \
        --schedule="0 4 * * *" \
        --time-zone="Europe/Istanbul" \
        --topic=walker-analytics-refresh \
        --message-body='{"reason":"nightly"}'
"""

from __future__ import annotations

import datetime as dt
import io
import json
import logging
import os

import functions_framework
import pandas as pd
from google.cloud import bigquery, storage

from walker_analytics import cleaning, cohort, io as analytics_io, walker_info

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("refresh")

GCS_BUCKET = os.environ.get("GCS_BUCKET", "walker-analytics")
GCS_PREFIX = os.environ.get("GCS_PREFIX", "raw")
BQ_DATASET = os.environ.get("BQ_DATASET", "walker_analytics")
BQ_LOCATION = os.environ.get("BQ_LOCATION", "europe-west1")

SOURCES = {"walkers": "walkers.csv", "walks": "walks.csv", "demands": "demands.csv"}


def _read_csv_from_gcs(client: storage.Client, name: str) -> pd.DataFrame:
    blob = client.bucket(GCS_BUCKET).blob(f"{GCS_PREFIX}/{SOURCES[name]}")
    log.info("reading gs://%s/%s/%s", GCS_BUCKET, GCS_PREFIX, SOURCES[name])
    return pd.read_csv(io.BytesIO(blob.download_as_bytes()), dtype="object")


def _write_to_bigquery(client: bigquery.Client, frame: pd.DataFrame, table: str, run_ts: dt.datetime) -> int:
    """Replace the table wholesale and stamp every row with the run time.

    WRITE_TRUNCATE rather than an append: these are derived tables rebuilt from
    the full history every night, so an append would duplicate. The stamp lets
    downstream dashboards tell how fresh the numbers are.
    """
    payload = frame.reset_index()
    payload["_refreshed_at"] = run_ts

    table_id = f"{client.project}.{BQ_DATASET}.{table}"
    job = client.load_table_from_dataframe(
        payload,
        table_id,
        job_config=bigquery.LoadJobConfig(
            write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
            autodetect=True,
        ),
    )
    job.result()
    log.info("wrote %s rows to %s", len(payload), table_id)
    return len(payload)


@functions_framework.cloud_event
def refresh_walker_analytics(cloud_event) -> dict:
    """Entry point. Rebuilds both derived tables and loads them into BigQuery."""
    run_ts = dt.datetime.now(dt.timezone.utc)
    log.info("refresh started at %s", run_ts.isoformat())

    gcs = storage.Client()
    bq = bigquery.Client(location=BQ_LOCATION)

    raw = {name: _read_csv_from_gcs(gcs, name) for name in SOURCES}

    # The raw extracts carry the source schema (`walkid`, `checkintime`, ...);
    # the cleaners expect the snake_case names. Reuse the one rename map the
    # notebooks use rather than restating it here.
    walkers = cleaning.clean_walkers(raw["walkers"].rename(columns=analytics_io.WALKER_RENAMES))
    walks = cleaning.clean_walks(raw["walks"].rename(columns=analytics_io.WALK_RENAMES))
    demands = cleaning.clean_demands(raw["demands"].rename(columns=analytics_io.DEMAND_RENAMES))
    walkers, walks, demands = cleaning.harmonise_places(walkers, walks, demands)

    info = walker_info.build_walker_basic_info(walkers, walks, demands)
    cohort_table = cohort.build_cohort_table(walks)

    # Fail loudly rather than publishing a silently broken table. A scheduled job
    # that quietly writes wrong numbers is worse than one that pages someone.
    #
    # Only the schema-invariant checks may *block* publication. The three count
    # checks (730 rows / 280 non-transactors / 355 roster overlap) describe the
    # February 2021 snapshot, so on any refreshed extract they are expected to
    # move -- gating on them would take the job down permanently the first time
    # somebody signs up. They are logged as a drift warning instead.
    recon = walker_info.reconciliation(info)
    blocking = recon[recon["check"].isin(walker_info.STRUCTURAL_CHECKS)]
    if not blocking["pass"].all():
        failures = blocking[~blocking["pass"]].to_dict("records")
        raise RuntimeError(f"reconciliation failed, refusing to publish: {failures}")

    drifted = recon[~recon["check"].isin(walker_info.STRUCTURAL_CHECKS) & ~recon["pass"]]
    if not drifted.empty:
        log.warning("snapshot counts moved since the reference extract: %s",
                    drifted.to_dict("records"))

    # The cohort table carries display names ("First Service Count"), which are
    # not valid BigQuery field names on the parquet load path. The
    # notebook keeps the spaced names; only the published copy is snake_cased.
    cohort_bq = cohort_table.rename(columns=lambda c: c.lower().replace(" ", "_"))

    written = {
        "walker_basic_info": _write_to_bigquery(bq, info, "walker_basic_info", run_ts),
        "walker_cohort": _write_to_bigquery(bq, cohort_bq, "walker_cohort", run_ts),
    }

    result = {"status": "ok", "refreshed_at": run_ts.isoformat(), "rows": written}
    log.info(json.dumps(result))
    return result
