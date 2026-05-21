-- title: Downtime minutes grouped by reason code
-- target_database: factory.db
-- carve_out: none
-- keywords: downtime, reason, stoppage, outage, downtime by reason, line stopped
-- param: start_date | value | date
-- param: end_date   | value | date
-- param: row_limit  | value | int  | default=100
SELECT
    reason_code,
    COUNT(*)              AS event_count,
    SUM(duration_minutes) AS total_downtime_minutes
FROM downtime_events
WHERE date(started_at) BETWEEN {start_date} AND {end_date}
GROUP BY reason_code
ORDER BY total_downtime_minutes DESC
LIMIT {row_limit};
