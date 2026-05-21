# Data dictionary — synthetic factory database

All data is invented for this demo. The database (`factory.db`) is a single
SQLite file rebuilt deterministically from `data/schema.sql` and `data/seed.py`.

## production_lines
One row per production line on the (fictional) shop floor.

| Column | Type | Notes |
|---|---|---|
| line_id | TEXT | Primary key, e.g. `L-100` |
| line_name | TEXT | Human-readable name |
| plant_area | TEXT | `Assembly`, `Coating`, `Packaging`, `Testing` |
| commissioned_date | TEXT | ISO date |

## work_orders
A unit of planned production on a line.

| Column | Type | Notes |
|---|---|---|
| work_order_id | TEXT | Primary key, e.g. `WO-1001` |
| line_id | TEXT | FK → production_lines |
| product_code | TEXT | `PRD-A`, `PRD-B`, `PRD-C` |
| planned_qty | INTEGER | Planned unit count |
| status | TEXT | `planned`, `running`, `complete`, `on_hold` |
| started_at | TEXT | ISO timestamp, nullable |
| completed_at | TEXT | ISO timestamp, nullable |

## yield_records
Daily produced / scrapped counts — one row per line per day.

| Column | Type | Notes |
|---|---|---|
| yield_record_id | INTEGER | Primary key |
| work_order_id | TEXT | FK → work_orders |
| line_id | TEXT | FK → production_lines |
| recorded_date | TEXT | ISO date |
| units_produced | INTEGER | Good units |
| units_scrapped | INTEGER | Scrapped units |

## downtime_events
Discrete line-stoppage events.

| Column | Type | Notes |
|---|---|---|
| downtime_event_id | INTEGER | Primary key |
| line_id | TEXT | FK → production_lines |
| started_at | TEXT | ISO timestamp |
| ended_at | TEXT | ISO timestamp |
| duration_minutes | INTEGER | Stoppage length |
| reason_code | TEXT | `MECH`, `ELEC`, `CHANGEOVER`, `MATERIAL`, `QUALITY` |
| shift | TEXT | `A`, `B`, `C` |

## measurements
An **attribute store (EAV)**: one row per (entity, attribute, timestamp)
reading. The entity key is `work_order_id`.

| Column | Type | Notes |
|---|---|---|
| measurement_id | INTEGER | Primary key |
| work_order_id | TEXT | FK → work_orders — **the entity key** |
| line_id | TEXT | FK → production_lines |
| attribute_name | TEXT | `temperature_c`, `pressure_kpa`, `cycle_time_s` |
| attribute_value | REAL | The reading |
| recorded_at | TEXT | ISO timestamp |

A query against `measurements` that does not pin `work_order_id` with an
equality predicate can scan the whole attribute store. The governance gate's
`eav-key-predicate` rule warns about that pattern.
