"""Generate a small, schema-compatible synthetic dataset for demos and CI.

The raw marketplace extracts are proprietary and are not distributed with the
repository. This script writes three ``.xlsx`` workbooks with the same column
schema as the real inputs, deliberately preserving several of the data traps the
analysis has to handle:

* mixed datetime serialisations in one column;
* ``duration`` constant at ``45.0`` on every row;
* ratings encoded as ``"(mean, count)"`` strings where ``(0.0, 0)`` means unrated;
* a bidding log with several walkers per order and some single-bid orders;
* accented and ASCII-folded district spellings;
* unused/constant fields and a failed GPS fix outside the Istanbul bounding box.

The generated IDs are simple dummy strings (``W0001``, ...) and the coordinates
are generic placeholders, not real locations. Numbers produced from this data
will not match the results reported in the committed notebooks.

Usage::

    python scripts/make_synthetic_data.py [--out data/raw]
"""

from __future__ import annotations

import argparse
import datetime as dt
import random
from pathlib import Path

import pandas as pd


SEED = 7

DISTRICTS = [
    ("Kadıköy", ["Kadıköy", "Kadıköy", "Kadikoy"]),
    ("Beşiktaş", ["Beşiktaş", "Beşiktaş", "Besiktas"]),
    ("Şişli", ["Şişli", "Sisli"]),
    ("Kağıthane", ["Kağıthane", "Kâğıthane", "Kagithane"]),
    ("Üsküdar", ["Üsküdar", "Uskudar"]),
    ("Maltepe", ["Maltepe"]),
]

SERVICE_TYPES = ["Planned", "Planned", "AdHoc", "Customize", "Package"]
WALKING_TYPES = ["Planned", "Planned", "AdHoc", "Customize", "Package"]


def _fmt_time(value: dt.datetime, variant: int) -> str:
    """Serialise one timestamp in one of the formats seen in the real extract."""
    if variant == 0:
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if variant == 1:
        return value.strftime("%Y-%m-%d %H:%M:%S").replace(" 0", " ")  # single-digit hour
    if variant == 2:
        return value.strftime("%Y-%m-%dT%H:%M:%S")
    if variant == 3:
        return value.strftime("%Y/%m/%d %H:%M:%S")
    if variant == 4:
        return value.strftime("%Y.%m.%dT%H:%M:%S")
    return value.strftime("%Y%m%dT%H:%M:%S")


def _pick_district(rng: random.Random) -> str:
    canonical, variants = rng.choice(DISTRICTS)
    return rng.choice(variants)


def _rating_tuple(rng: random.Random) -> str:
    if rng.random() < 0.45:
        return "(0.0, 0)"
    count = rng.randint(1, 80)
    mean = round(rng.uniform(3.2, 5.0), 1)
    return f"({mean}, {count})"


def _walk_rows(
    rng: random.Random,
    order_id: str,
    walker_id: str,
    owner_id: str,
    dog_id: str,
    service_type: str,
    when: dt.datetime,
    walk_id: str,
) -> dict:
    start = when + dt.timedelta(minutes=rng.randint(-20, 120))
    duration_min = rng.choice([rng.randint(25, 95)] * 12 + [-15, 400])
    end = start + dt.timedelta(minutes=duration_min)
    distance = rng.choice([round(rng.uniform(0.2, 6.0), 2)] * 15 + [0.0, 14500.0])
    return {
        "walkid": walk_id,
        "walkingid": order_id,
        "walkerid": walker_id,
        "ownerid": owner_id,
        "dogid": dog_id,
        "walkingtype": "AdHoc" if service_type == "AdHoc" else rng.choice(WALKING_TYPES),
        "duration": 45.0,
        "checkintime": _fmt_time(start, rng.randrange(6)),
        "endtime": _fmt_time(end, rng.randrange(6)),
        "distance": distance,
        "district": _pick_district(rng),
        "neighborhood": None if rng.random() < 0.7 else "Central",
    }


def make_dataset(out_dir: Path, seed: int = SEED) -> dict[str, int]:
    rng = random.Random(seed)
    out_dir.mkdir(parents=True, exist_ok=True)

    # --- roster --------------------------------------------------------- #
    n_roster = 60
    roster_ids = [f"W{i:04d}" for i in range(1, n_roster + 1)]
    off_roster_ids = [f"W{i:04d}" for i in range(n_roster + 1, n_roster + 31)]
    all_walker_ids = roster_ids + off_roster_ids

    walkers = []
    for wid in roster_ids:
        signup = dt.datetime(2019, 1, 2) + dt.timedelta(
            days=rng.randint(0, 780), hours=rng.randint(0, 23)
        )
        walkers.append(
            {
                "id": wid,
                "gender": rng.choice(["Male", "male", "M", "Female", "F", "f", "Other"]),
                "signuptime": _fmt_time(signup, rng.randrange(6)),
                "walker_province": rng.choice(["İstanbul"] * 12 + ["izmir"]),
                "walker_district": _pick_district(rng),
                "walker_neighborhood": None if rng.random() < 0.5 else "Central",
            }
        )
    walkers_df = pd.DataFrame(walkers)

    # --- bidding log + walks -------------------------------------------- #
    # Orders are created between 2020-07-01 and 2021-02-20 (the demand window).
    # Roughly half are filled by one of the bidding walkers; the rest stay open.
    demand_rows = []
    walk_rows = []
    order_counter = 1
    walk_counter = 1
    window_start = dt.datetime(2020, 7, 1, 8, 0)
    window_days = 230

    for _ in range(90):
        order_id = f"O{order_counter:05d}"
        order_counter += 1
        when = window_start + dt.timedelta(
            days=rng.randint(0, window_days), minutes=rng.randint(0, 600)
        )
        service_type = rng.choice(SERVICE_TYPES)
        owner_id = f"OW{rng.randint(1, 70):04d}"
        dog_id = f"D{rng.randint(1, 80):04d}"
        n_bids = 1 if rng.random() < 0.57 else rng.randint(2, 5)
        bidders = rng.sample(all_walker_ids, k=n_bids)
        winner = rng.choice(bidders) if rng.random() < 0.38 else None

        for wid in bidders:
            group = rng.choice(["TypeA", "TypeB", "TypeC", "Deactivated"])
            district = _pick_district(rng)
            lat, lon = (41.0 + rng.uniform(0.0, 0.25), 29.0 + rng.uniform(0.0, 0.35))
            geo = "(6e-05, 4e-05)" if rng.random() < 0.01 else f"({lat:.5f}, {lon:.5f})"
            demand_rows.append(
                {
                    "orderid": order_id,
                    "walkerid": wid,
                    "demandtime": _fmt_time(when, rng.randrange(6)),
                    "dogid": dog_id,
                    "finishedservicecount": rng.randint(0, 250),
                    "finishedservicecountbydogid": rng.randint(0, 8),
                    "ispreferred": rng.choice([None, None, None, 1]),
                    "matchingid": f"M{len(demand_rows) + 1:06d}",
                    "ownerid": owner_id,
                    "servicetype": service_type,
                    "walkerdistrict": district,
                    "walkerneighborhood": None if rng.random() < 0.2 else "Central",
                    "walkerdograteresponse": _rating_tuple(rng),
                    "walkergeo": geo,
                    "walkergroup": group,
                    "walkerrateresponse": _rating_tuple(rng),
                }
            )

        if winner is not None:
            # Multi-walk packages deliver more than one service per order.
            deliveries = rng.choice([1, 1, 1, 2]) if service_type in ("Customize", "Package") else 1
            for _ in range(deliveries):
                walk_rows.append(
                    _walk_rows(
                        rng,
                        order_id,
                        winner,
                        owner_id,
                        dog_id,
                        service_type,
                        when + dt.timedelta(days=rng.randint(1, 5)),
                        f"WK{walk_counter:06d}",
                    )
                )
                walk_counter += 1

    # Add pre-demand-window walks (2019-01-03 onward) so the coverage-window
    # trap exists in the synthetic data too.
    for _ in range(90):
        when = dt.datetime(2019, 1, 3, 8, 0) + dt.timedelta(
            days=rng.randint(0, 520), minutes=rng.randint(0, 600)
        )
        walk_rows.append(
            _walk_rows(
                rng,
                f"O{90000 + walk_counter:05d}",
                rng.choice(all_walker_ids),
                f"OW{rng.randint(1, 70):04d}",
                f"D{rng.randint(1, 80):04d}",
                rng.choice(SERVICE_TYPES),
                when,
                f"WK{walk_counter:06d}",
            )
        )
        walk_counter += 1

    # Pin a couple of recent walks to the reference date range for recency
    # features, without copying any real records.
    walks_df = pd.DataFrame(walk_rows)
    demands_df = pd.DataFrame(demand_rows)

    # --- write workbooks ------------------------------------------------ #
    with pd.ExcelWriter(out_dir / "walkers.xlsx", engine="openpyxl") as writer:
        walkers_df.to_excel(writer, sheet_name="walkers", index=False)
    with pd.ExcelWriter(out_dir / "walks.xlsx", engine="openpyxl") as writer:
        walks_df.to_excel(writer, sheet_name="walks", index=False)
        pd.DataFrame(
            {
                "unique": [f"WK{i:06d}" for i in range(1, min(10, len(walks_df)) + 1)],
                "Sheet1": ["730", "1130", "355"] + [None] * 7,
            }
        ).to_excel(writer, sheet_name="Sheet1", index=False)
    with pd.ExcelWriter(out_dir / "demands.xlsx", engine="openpyxl") as writer:
        demands_df.to_excel(writer, sheet_name="demands", index=False)

    return {
        "walkers": len(walkers_df),
        "walks": len(walks_df),
        "demands": len(demands_df),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Directory to write the three workbooks into (default: WALKER_DATA_DIR or data/raw)",
    )
    args = parser.parse_args()
    if args.out is None:
        from walker_analytics import config as cfg

        out_dir = cfg.DATA_RAW
    else:
        out_dir = args.out
    counts = make_dataset(out_dir)
    print(
        "synthetic data written to "
        f"{out_dir}: walkers={counts['walkers']}, walks={counts['walks']}, "
        f"demands={counts['demands']}"
    )


if __name__ == "__main__":
    main()
