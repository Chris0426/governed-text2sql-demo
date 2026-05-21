-- title: Work orders for a line filtered by status
-- target_database: factory.db
-- carve_out: none
-- keywords: work order, work orders, order status, job status, jobs on line
-- param: line_id     | value      | text
-- param: status      | value      | text
-- param: sort_column | identifier | identifier | default=started_at | allowed=started_at,planned_qty,work_order_id
-- param: row_limit   | value      | int        | default=100
SELECT
    work_order_id,
    product_code,
    planned_qty,
    status,
    started_at,
    completed_at
FROM work_orders
WHERE line_id = {line_id}
  AND status = {status}
ORDER BY {sort_column}
LIMIT {row_limit};
