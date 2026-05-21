-- title: Attribute-store measurement lookup by line
-- target_database: factory.db
-- carve_out: none
-- keywords: measurement, measurements, reading, readings, sensor, attribute, temperature, pressure, cycle time
-- param: line_id        | value | text
-- param: attribute_name | value | text
-- param: start_date     | value | date
-- param: end_date       | value | date
-- param: row_limit      | value | int  | default=50
--
-- NOTE: this template filters the `measurements` attribute store by `line_id`,
-- not by the entity key `work_order_id`. The `eav-key-predicate` validator rule
-- raises a `warn` finding for exactly this pattern (a potentially wide scan of
-- the attribute store). It is intentional — the demo needs a live warning.
SELECT
    work_order_id,
    attribute_name,
    attribute_value,
    recorded_at
FROM measurements
WHERE line_id = {line_id}
  AND attribute_name = {attribute_name}
  AND date(recorded_at) BETWEEN {start_date} AND {end_date}
ORDER BY recorded_at
LIMIT {row_limit};
