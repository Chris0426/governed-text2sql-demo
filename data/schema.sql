-- Synthetic manufacturing schema for the governed text-to-SQL demo.
-- 100% invented data — no real plant, product, or system is represented here.
--
-- Five tables describe a generic discrete-manufacturing shop floor. One of them
-- (`measurements`) is an attribute store (EAV) so the EAV-related validator
-- rule has something to inspect.

PRAGMA foreign_keys = ON;

-- Production lines on the (fictional) shop floor.
CREATE TABLE production_lines (
    line_id           TEXT PRIMARY KEY,   -- e.g. 'L-100'
    line_name         TEXT NOT NULL,
    plant_area        TEXT NOT NULL,      -- 'Assembly', 'Coating', ...
    commissioned_date TEXT NOT NULL       -- ISO date
);

-- A unit of planned production on a line.
CREATE TABLE work_orders (
    work_order_id TEXT PRIMARY KEY,       -- e.g. 'WO-1001'
    line_id       TEXT NOT NULL REFERENCES production_lines(line_id),
    product_code  TEXT NOT NULL,          -- 'PRD-A', 'PRD-B', 'PRD-C'
    planned_qty   INTEGER NOT NULL,
    status        TEXT NOT NULL,          -- 'planned' | 'running' | 'complete' | 'on_hold'
    started_at    TEXT,                   -- ISO timestamp, nullable
    completed_at  TEXT                    -- ISO timestamp, nullable
);

-- Daily produced / scrapped counts, one row per line per day.
CREATE TABLE yield_records (
    yield_record_id INTEGER PRIMARY KEY,
    work_order_id   TEXT NOT NULL REFERENCES work_orders(work_order_id),
    line_id         TEXT NOT NULL REFERENCES production_lines(line_id),
    recorded_date   TEXT NOT NULL,        -- ISO date
    units_produced  INTEGER NOT NULL,
    units_scrapped  INTEGER NOT NULL
);

-- Discrete line-stoppage events.
CREATE TABLE downtime_events (
    downtime_event_id INTEGER PRIMARY KEY,
    line_id           TEXT NOT NULL REFERENCES production_lines(line_id),
    started_at        TEXT NOT NULL,      -- ISO timestamp
    ended_at          TEXT NOT NULL,      -- ISO timestamp
    duration_minutes  INTEGER NOT NULL,
    reason_code       TEXT NOT NULL,      -- 'MECH' | 'ELEC' | 'CHANGEOVER' | 'MATERIAL' | 'QUALITY'
    shift             TEXT NOT NULL       -- 'A' | 'B' | 'C'
);

-- Attribute store (EAV): one row per (entity, attribute, timestamp) reading.
-- The entity key is `work_order_id`. Queries that do not pin the entity key
-- can scan the whole store — the `eav-key-predicate` validator rule warns
-- about exactly that pattern.
CREATE TABLE measurements (
    measurement_id  INTEGER PRIMARY KEY,
    work_order_id   TEXT NOT NULL REFERENCES work_orders(work_order_id),
    line_id         TEXT NOT NULL REFERENCES production_lines(line_id),
    attribute_name  TEXT NOT NULL,        -- 'temperature_c' | 'pressure_kpa' | 'cycle_time_s'
    attribute_value REAL NOT NULL,
    recorded_at     TEXT NOT NULL         -- ISO timestamp
);
