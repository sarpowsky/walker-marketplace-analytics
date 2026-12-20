"""Single source of truth for paths, reference dates and cleaning thresholds.

Every cleaning threshold, business-rule window and reference date lives here so
that an assumption can be changed in one place and re-run end to end. Purely
presentational choices (analysis bin edges, plot filters) stay with the
analyses that use them.
"""

from __future__ import annotations

import datetime as dt
import os
from pathlib import Path

# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #
PROJECT_ROOT = Path(__file__).resolve().parents[2]
# Raw inputs are proprietary and not distributed with the repository. Set
# WALKER_DATA_DIR to the directory that holds the three source extracts
# (walkers, walks and demands, as .xlsx or .csv) when running locally.
_RAW_ENV = os.environ.get("WALKER_DATA_DIR")
DATA_RAW = (
    Path(_RAW_ENV).expanduser().resolve()
    if _RAW_ENV
    else PROJECT_ROOT / "data" / "raw"
)
DATA_PROCESSED = PROJECT_ROOT / "data" / "processed"
REPORTS = PROJECT_ROOT / "reports"
FIGURES = REPORTS / "figures"

WALKERS_XLSX = DATA_RAW / "walkers.xlsx"
WALKS_XLSX = DATA_RAW / "walks.xlsx"
DEMANDS_XLSX = DATA_RAW / "demands.xlsx"

WALKERS_CSV = DATA_RAW / "walkers.csv"
WALKS_CSV = DATA_RAW / "walks.csv"
DEMANDS_CSV = DATA_RAW / "demands.csv"

# --------------------------------------------------------------------------- #
# Reference dates
# --------------------------------------------------------------------------- #
# Assumption #1: the dataset is historic, so "today" is the timestamp of the
# most recent walk rather than the real clock.
# Verified in notebook 01: max(walks.checkintime) == max(demands.demandtime) date.
TODAY = dt.datetime(2021, 2, 26, 17, 45, 0)
TODAY_DATE = TODAY.date()

# The demands table only starts here. Walks start 2019-01-03, i.e. 18 months
# earlier. Any metric that mixes the two tables is only trustworthy inside this
# window -- see docs/01-assumptions-and-adjustments.md.
DEMAND_WINDOW_START = dt.datetime(2020, 7, 1)

# Machine-learning cutoff: 30 days before TODAY so the "next 30 days" label
# window is fully observed inside the data.
ML_CUTOFF = TODAY - dt.timedelta(days=30)

# --------------------------------------------------------------------------- #
# Business rule windows (days)
# --------------------------------------------------------------------------- #
ACTIVITY_WINDOW_DAYS = 30      # activityTag / lastMonthWalks lookback
FIRST_WEEK_DAYS = 7            # firstWalkInWeek
COHORT_FIRST_DAYS = 30         # "First Service" grace period after first walk
COHORT_PASSIVE_MIN_DAYS = 30   # gap >= 30 and < 60  -> Return From Passive
COHORT_LOST_MIN_DAYS = 60      # gap >= 60           -> Return From Lost
COHORT_STICKY_DAYS = 30        # a return label sticks for this many days
ELIGIBILITY_LOOKBACK_DAYS = 60  # ML population: any activity this close to the cutoff

# --------------------------------------------------------------------------- #
# Cleaning thresholds (each one is defended in docs/01)
# --------------------------------------------------------------------------- #
# `duration` in the raw file is the constant 45.0 for every row, so real walk
# length must be derived from endtime - checkintime. That derived value contains
# negatives and multi-day outliers, so it is validity-bounded rather than trusted.
DURATION_MIN_MINUTES = 5
DURATION_MAX_MINUTES = 240

# Istanbul-scale walk distances. p99 of the raw column is 12.9 km; the maximum is
# an impossible 9,147 km.
DISTANCE_MIN_KM = 0.0
DISTANCE_MAX_KM = 20.0

# Bounding box for Istanbul, used to invalidate null-island coordinates.
LAT_BOUNDS = (40.7, 41.4)
LON_BOUNDS = (27.9, 29.6)

# --------------------------------------------------------------------------- #
# Expected shapes -- asserted in notebook 01 so silent data drift is caught.
# --------------------------------------------------------------------------- #
# NOTE on row counts: below the last data row the sheets carry 269 / 2 / 2 extra
# <row> elements (999 / 18,331 / 22,804 in total, excluding the header). They are
# not blank rows in the usual sense -- each holds one or two *value-less* cells
# that exist only to carry a style, e.g. `<row r="732"><c r="D732" s="3"/></row>`
# -- so the exporter formatted a column further down than the data goes.
# openpyxl materialises no values for them and pandas therefore reads the real
# counts below directly. Reported in notebook 01 rather than asserted here.
EXPECTED = {
    "walkers_rows": 730,
    "walks_rows": 18329,
    "demands_rows": 22802,
    "walkers_in_walks": 1129,
    "walkers_in_demands": 959,
    "roster_walk_intersection": 355,
    "no_walk_no_demand": 280,
}

RANDOM_STATE = 42
