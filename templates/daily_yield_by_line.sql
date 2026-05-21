-- title: Daily yield by production line
-- target_database: factory.db
-- carve_out: none
-- keywords: yield, daily yield, units produced, production output, produced
-- param: line_id    | value | text
-- param: start_date | value | date
-- param: end_date   | value | date
-- param: row_limit  | value | int  | default=100
SELECT
    recorded_date,
    SUM(units_produced) AS units_produced,
    SUM(units_scrapped) AS units_scrapped
FROM yield_records
WHERE line_id = {line_id}
  AND recorded_date BETWEEN {start_date} AND {end_date}
GROUP BY recorded_date
ORDER BY recorded_date
LIMIT {row_limit};
