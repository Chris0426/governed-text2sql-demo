# Template authoring guide

A template is a single `.sql` file in `templates/`. The file stem is the
template ID (e.g. `daily_yield_by_line.sql` → `daily_yield_by_line`).

## Metadata header

The file begins with a block of `-- key: value` comment lines:

```
-- title: Daily yield by production line
-- target_database: factory.db
-- carve_out: none
-- keywords: yield, daily yield, units produced
-- param: line_id    | value | text
-- param: start_date | value | date
-- param: row_limit  | value | int  | default=100
```

- **title** — human-readable description.
- **target_database** — the database the template runs against.
- **carve_out** — `none`, or a carve-out trigger name for a high-risk category.
- **keywords** — comma-separated; used by the CLI's deterministic matcher to
  select a template from a plain-language query.
- **param** — one line per `{placeholder}` in the SQL body (see below).

## Parameters

Every `{name}` placeholder in the SQL body needs one `-- param:` line:

```
-- param: <name> | <kind> | <type> | [default=...] [allowed=a,b,c]
```

- **kind `value`** — a bound value. The renderer replaces `{name}` with a
  driver placeholder (`?`) and passes the value separately, so it can never be
  interpreted as SQL. Types: `int`, `date`, `text`.
- **kind `identifier`** — a SQL identifier (e.g. an `ORDER BY` column). The
  renderer checks it against a strict identifier regex and, if an `allowed`
  list is given, against that list, then substitutes it literally. Use this
  only where a bound placeholder is not legal SQL.

A param with no `default=` is required. The promotion register adds approval
status, SME sign-off, and a freshness caveat on top of this file.

## SQL body rules

- `SELECT` only — read-only.
- Always include an explicit `LIMIT` (typically `LIMIT {row_limit}`).
- No statement stacking, no `ATTACH`/`PRAGMA`/other non-query constructs.

The validator (`governed_sql/validator.py`) enforces all of the above on the
final rendered SQL before it can execute.
