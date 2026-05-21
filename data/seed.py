"""Build `factory.db` — the synthetic SQLite database for the demo.

100% invented data, generated deterministically (fixed RNG seed) so the demo
and its recorded GIF are reproducible. Run directly to (re)build the database:

    python data/seed.py

`governed_sql.database.bootstrap()` also calls `build()` automatically the
first time the database is needed.
"""

from __future__ import annotations

import random
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = REPO_ROOT / "data" / "schema.sql"
DB_PATH = REPO_ROOT / "factory.db"

RNG_SEED = 20260521
APRIL = [datetime(2026, 4, d) for d in range(1, 31)]

LINES = [
    ("L-100", "Assembly Line 100", "Assembly", "2023-06-12"),
    ("L-200", "Coating Line 200", "Coating", "2022-11-03"),
    ("L-300", "Packaging Line 300", "Packaging", "2024-02-20"),
    ("L-400", "Testing Line 400", "Testing", "2023-09-01"),
]
PRODUCTS = ["PRD-A", "PRD-B", "PRD-C"]
WORK_ORDER_STATUSES = ["complete", "complete", "complete", "running", "planned", "on_hold"]
REASON_CODES = ["MECH", "ELEC", "CHANGEOVER", "MATERIAL", "QUALITY"]
SHIFTS = ["A", "B", "C"]
ATTRIBUTES = {
    "temperature_c": (60.0, 95.0),
    "pressure_kpa": (100.0, 260.0),
    "cycle_time_s": (8.0, 40.0),
}


def _ts(day: datetime, hour: int, minute: int) -> str:
    return day.replace(hour=hour, minute=minute, second=0).strftime("%Y-%m-%d %H:%M:%S")


def build(force: bool = True) -> Path:
    """Create `factory.db` from the schema plus deterministic synthetic data."""
    if DB_PATH.exists():
        if not force:
            return DB_PATH
        DB_PATH.unlink()

    rng = random.Random(RNG_SEED)
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))

        # production_lines
        conn.executemany(
            "INSERT INTO production_lines VALUES (?, ?, ?, ?)", LINES
        )

        # work_orders — 4 per line, WO-1001 .. WO-1016
        line_ids = [row[0] for row in LINES]
        work_orders_by_line: dict[str, list[str]] = {lid: [] for lid in line_ids}
        work_order_rows = []
        for i in range(16):
            wo_id = f"WO-{1001 + i}"
            line_id = line_ids[i % 4]
            work_orders_by_line[line_id].append(wo_id)
            status = WORK_ORDER_STATUSES[i % len(WORK_ORDER_STATUSES)]
            start_day = rng.choice(APRIL[:20])
            started_at = _ts(start_day, rng.randint(6, 10), rng.choice([0, 15, 30]))
            completed_at = None
            if status == "complete":
                completed_at = _ts(
                    start_day + timedelta(days=rng.randint(1, 6)),
                    rng.randint(14, 22), rng.choice([0, 15, 30]),
                )
            elif status == "planned":
                started_at = None
            work_order_rows.append(
                (wo_id, line_id, rng.choice(PRODUCTS),
                 rng.randint(5, 50) * 100, status, started_at, completed_at)
            )
        conn.executemany(
            "INSERT INTO work_orders VALUES (?, ?, ?, ?, ?, ?, ?)", work_order_rows
        )

        # yield_records — one row per line per day in April
        yield_rows = []
        yid = 0
        for line_id in line_ids:
            for day in APRIL:
                yid += 1
                produced = rng.randint(200, 520)
                scrapped = rng.randint(4, 45)
                yield_rows.append(
                    (yid, rng.choice(work_orders_by_line[line_id]), line_id,
                     day.strftime("%Y-%m-%d"), produced, scrapped)
                )
        conn.executemany(
            "INSERT INTO yield_records VALUES (?, ?, ?, ?, ?, ?)", yield_rows
        )

        # downtime_events — 45 events scattered across April
        downtime_rows = []
        for did in range(1, 46):
            line_id = rng.choice(line_ids)
            day = rng.choice(APRIL)
            start_hour = rng.randint(0, 21)
            duration = rng.randint(5, 180)
            start_dt = day.replace(hour=start_hour, minute=rng.choice([0, 20, 40]))
            end_dt = start_dt + timedelta(minutes=duration)
            downtime_rows.append(
                (did, line_id,
                 start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                 end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                 duration, rng.choice(REASON_CODES), rng.choice(SHIFTS))
            )
        conn.executemany(
            "INSERT INTO downtime_events VALUES (?, ?, ?, ?, ?, ?, ?)", downtime_rows
        )

        # measurements — EAV: per line, per attribute, ~12 days
        measurement_rows = []
        mid = 0
        for line_id in line_ids:
            for attr, (lo, hi) in ATTRIBUTES.items():
                for day in rng.sample(APRIL, 12):
                    mid += 1
                    measurement_rows.append(
                        (mid, rng.choice(work_orders_by_line[line_id]), line_id,
                         attr, round(rng.uniform(lo, hi), 2),
                         _ts(day, rng.randint(7, 20), rng.choice([5, 25, 45])))
                    )
        conn.executemany(
            "INSERT INTO measurements VALUES (?, ?, ?, ?, ?, ?)", measurement_rows
        )

        conn.commit()
    finally:
        conn.close()
    return DB_PATH


if __name__ == "__main__":
    path = build(force=True)
    print(f"Built synthetic database: {path}")
