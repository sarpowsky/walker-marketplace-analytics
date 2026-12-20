"""Loading the three source tables.

The source extracts arrive as ``.xlsx`` workbooks; :func:`export_raw_csv` can
write CSV equivalents alongside them, and the loaders prefer a CSV if one is
present. The raw files are not part of this repository -- point
``WALKER_DATA_DIR`` at a local copy (or generate a schema-compatible synthetic
set with ``scripts/make_synthetic_data.py``). ``walks.xlsx`` additionally carries
two extra sheets (``unique`` and ``Sheet1``) that are working sheets rather than
input data; :func:`load_extra_sheet` reads one of them for the audit only.
"""

from __future__ import annotations

import pandas as pd

from . import config as cfg

# Column names are normalised to snake_case here so downstream code never has to
# care that walkers.xlsx uses `walker_district` while demands.xlsx uses
# `walkerdistrict`. These maps are public because every entry point into the
# `cleaning` module needs them -- including the Cloud Function, which reads the
# same raw schema from Cloud Storage rather than from the workbooks.
WALKER_RENAMES = {
    "id": "walker_id",
    "walker_province": "walker_province",
    "walker_district": "walker_district",
    "walker_neighborhood": "walker_neighborhood",
}
WALK_RENAMES = {
    "ownerid": "owner_id",
    "walkid": "walk_id",
    "walkerid": "walker_id",
    "walkingid": "walking_id",
    "dogid": "dog_id",
    "walkingtype": "walking_type",
    "checkintime": "checkin_time",
    "endtime": "end_time",
}
DEMAND_RENAMES = {
    "orderid": "order_id",
    "walkerid": "walker_id",
    "demandtime": "demand_time",
    "dogid": "dog_id",
    "finishedservicecount": "finished_service_count",
    "finishedservicecountbydogid": "finished_service_count_by_dog",
    "ispreferred": "is_preferred",
    "matchingid": "matching_id",
    "ownerid": "owner_id",
    "servicetype": "service_type",
    "walkerdistrict": "walker_district",
    "walkerneighborhood": "walker_neighborhood",
    "walkerdograteresponse": "walker_dog_rate_response",
    "walkergeo": "walker_geo",
    "walkergroup": "walker_group",
    "walkerrateresponse": "walker_rate_response",
}


def _read(xlsx_path, csv_path, sheet_name=0) -> pd.DataFrame:
    """Prefer the CSV export when it exists, otherwise read the workbook."""
    if csv_path.exists():
        return pd.read_csv(csv_path, dtype="object")
    return pd.read_excel(xlsx_path, sheet_name=sheet_name, dtype="object")


def _drop_index_column(df: pd.DataFrame) -> pd.DataFrame:
    """Remove the unnamed pandas export index that leads walkers/walks."""
    junk = [c for c in df.columns if str(c).startswith("Unnamed") or str(c).strip() == ""]
    return df.drop(columns=junk)


def load_walkers_raw() -> pd.DataFrame:
    df = _drop_index_column(_read(cfg.WALKERS_XLSX, cfg.WALKERS_CSV, "walkers"))
    return df.rename(columns=WALKER_RENAMES)


def load_walks_raw() -> pd.DataFrame:
    df = _drop_index_column(_read(cfg.WALKS_XLSX, cfg.WALKS_CSV, "walks"))
    return df.rename(columns=WALK_RENAMES)


def load_demands_raw() -> pd.DataFrame:
    df = _drop_index_column(_read(cfg.DEMANDS_XLSX, cfg.DEMANDS_CSV, "demands"))
    return df.rename(columns=DEMAND_RENAMES)


def load_extra_sheet() -> pd.DataFrame:
    """``walks.xlsx!Sheet1`` -- a set-intersection working sheet in the workbook.

    Its header row reads ``730 | 1130 | Intersection`` with a first data value of
    ``355``, the same roster/activity gap the audit measures independently.
    """
    return pd.read_excel(cfg.WALKS_XLSX, sheet_name="Sheet1", dtype="object")


def export_raw_csv() -> dict[str, int]:
    """Write CSV copies of the three inputs beside the workbooks.

    Optional helper, not run by default. Once the CSVs exist the loaders above
    prefer them, so
    re-exporting changes which parser produces the raw frames.
    """
    written = {}
    for name, xlsx, csv, sheet in (
        ("walkers", cfg.WALKERS_XLSX, cfg.WALKERS_CSV, "walkers"),
        ("walks", cfg.WALKS_XLSX, cfg.WALKS_CSV, "walks"),
        ("demands", cfg.DEMANDS_XLSX, cfg.DEMANDS_CSV, "demands"),
    ):
        df = pd.read_excel(xlsx, sheet_name=sheet, dtype="object")
        df = _drop_index_column(df)
        df.to_csv(csv, index=False)
        written[name] = len(df)
    return written
