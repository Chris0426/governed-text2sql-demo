-- title: Scrap-rate analysis for production decisions
-- target_database: factory.db
-- carve_out: production_decision
-- keywords: scrap rate, scrap analysis, scrap rate analysis, yield loss, scrap percentage
-- param: line_id    | value | text
-- param: start_date | value | date
-- param: end_date   | value | date
-- param: row_limit  | value | int  | default=100
--
-- NOTE: the SQL below is read-only and structurally fine. This template is
-- tagged `carve_out: production_decision` — a high-risk query category. The
-- `carve-out-promotion` validator rule only lets a carve-out template run when
-- it is promoted to `validated` status AND SME-signed. In the promotion
-- register this template is still `reviewed` and unsigned, so the governance
-- gate blocks it. That is the deliberate "blocked" example in the demo.
SELECT
    recorded_date,
    SUM(units_produced) AS units_produced,
    SUM(units_scrapped) AS units_scrapped,
    ROUND(
        100.0 * SUM(units_scrapped)
        / NULLIF(SUM(units_produced) + SUM(units_scrapped), 0),
        2
    ) AS scrap_rate_pct
FROM yield_records
WHERE line_id = {line_id}
  AND recorded_date BETWEEN {start_date} AND {end_date}
GROUP BY recorded_date
ORDER BY recorded_date
LIMIT {row_limit};
