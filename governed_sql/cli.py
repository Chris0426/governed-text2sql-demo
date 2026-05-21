"""No-API-key CLI over the governed pipeline.

Takes a plain-language query, selects a template with the deterministic
keyword matcher (no LLM), then runs the full pipeline:

    match template -> render -> validate -> execute -> write audit

Usage:
    python -m governed_sql "show daily yield for line L-200 in April"
    python -m governed_sql --demo          # run the scripted demo sequence
    python -m governed_sql --rebuild-db    # rebuild factory.db from seed data
"""

from __future__ import annotations

import argparse
import os
import secrets
import sys

from . import database
from .matcher import match
from .pipeline import GovernanceError, PipelineResult, execute_template

CALLER = "cli-user"

# The scripted demo: one ALLOW, one ALLOW, one ALLOW+warning, one
# warn->block escalation, one carve-out block. This is what the GIF records.
DEMO_QUERIES = [
    "show daily yield for line L-200 from 2026-04-05 to 2026-04-12",
    "total downtime by reason between 2026-04-01 and 2026-04-30",
    "list temperature measurement readings for line L-200 from 2026-04-01 to 2026-04-30",
    "should we halt line L-200? pull its temperature measurement readings "
    "from 2026-04-01 to 2026-04-30",
    "run a scrap rate analysis for line L-200 from 2026-04-01 to 2026-04-30",
]

_USE_COLOR = True


def _c(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m" if _USE_COLOR else text


def _bold(t: str) -> str:  return _c(t, "1")
def _dim(t: str) -> str:   return _c(t, "90")
def _green(t: str) -> str: return _c(t, "32")
def _red(t: str) -> str:   return _c(t, "31")
def _yellow(t: str) -> str: return _c(t, "33")
def _cyan(t: str) -> str:  return _c(t, "36")


def _step(label: str, text: str) -> None:
    print(f"  {_cyan(label.ljust(9))} {text}")


def _print_sql(sql: str) -> None:
    print(f"  {_cyan('sql'.ljust(9))} {_dim('the exact string the validator checked')}")
    for line in sql.splitlines():
        print(f"             {_dim(line)}")


def _print_findings(result: PipelineResult) -> None:
    for finding in result.findings:
        if finding.severity == "block":
            mark, color = "✗", _red
        else:
            mark, color = "⚠", _yellow
        print(f"             {color(mark)} {color('[' + finding.rule_id + ']')} "
              f"{finding.message}")


def _print_table(columns: list[str], rows: list[dict], max_rows: int = 12) -> None:
    if not columns or not rows:
        print(f"             {_dim('(no rows)')}")
        return
    shown = rows[:max_rows]
    cells = [[("" if r.get(c) is None else str(r.get(c))) for c in columns]
             for r in shown]
    widths = [len(c) for c in columns]
    for row in cells:
        widths = [max(w, len(v)) for w, v in zip(widths, row)]

    header = "  ".join(col.ljust(widths[i]) for i, col in enumerate(columns))
    rule = "  ".join("-" * w for w in widths)
    print(f"             {_bold(header)}")
    print(f"             {_dim(rule)}")
    for row in cells:
        print("             " + "  ".join(v.ljust(widths[i])
                                          for i, v in enumerate(row)))
    if len(rows) > max_rows:
        print(f"             {_dim(f'... {len(rows) - max_rows} more row(s)')}")


def _render_result(result: PipelineResult) -> None:
    """Print the validate/execute/audit steps for a finished attempt."""
    if result.decision == "block":
        verdict = "BLOCK" + ("  (warn escalated)" if result.escalated else "")
        _step("validate", _red(_bold(verdict)))
        _print_findings(result)
        _step("audit", f"{result.audit_id}  {_dim('→ ' + result.audit_path)}  "
                        f"{_dim('(blocked attempt recorded)')}")
        print()
        print(f"  {_red(_bold('✗ BLOCKED by the governance gate'))}")
        return

    blocks = len(result.blocks)
    warns = len(result.warnings)
    summary = f"{_green(_bold('ALLOW'))}  ·  {blocks} blocking  ·  {warns} warning(s)"
    _step("validate", summary)
    if result.findings:
        _print_findings(result)

    elapsed = "n/a" if result.elapsed_ms is None else f"{result.elapsed_ms} ms"
    note = f"  {_dim('· freshness: ' + result.freshness_caveat)}" \
        if result.freshness_caveat else ""
    if result.error:
        _step("execute", _red(f"execution error: {result.error}"))
    else:
        _step("execute", f"{result.row_count} row(s) · {elapsed}"
                         f"{' · truncated' if result.truncated else ''}{note}")
    _step("audit", f"{result.audit_id}  {_dim('→ ' + result.audit_path)}")
    print()
    if not result.error:
        _print_table(result.columns, result.rows)
        print()
    print(f"  {_green(_bold('✓ ALLOWED'))}")


def run_query(query: str) -> int:
    """Match, run, and print one plain-language query. Returns an exit code."""
    width = 64
    print(_dim("═" * width))
    print(f" {_bold('QUERY')}   {query}")
    print(_dim("─" * width))

    selection = match(query)
    if selection is None:
        hint = "try wording it around yield, downtime, work orders, " \
               "measurements, or scrap rate"
        print(f"  {_yellow('no template matched this query')}")
        print(f"  {_dim(hint)}")
        print()
        return 2

    keyword_note = "· keywords: " + ", ".join(selection.matched_keywords)
    _step("match", f"{_bold(selection.template_id)}  {_dim(keyword_note)}")
    if selection.high_stakes:
        _step("", _yellow("high-stakes wording detected → warnings will escalate"))
    arg_text = ", ".join(f"{k}={v}" for k, v in sorted(selection.args.items()))
    _step("params", arg_text or _dim("(template defaults)"))

    request_id = "req-" + secrets.token_hex(4)
    try:
        result = execute_template(
            selection.template_id, selection.args,
            caller=CALLER, request_id=request_id,
            high_stakes=selection.high_stakes,
        )
    except GovernanceError as exc:
        result = exc.result
        if result.executed_sql:
            _print_sql(result.executed_sql)
        _render_result(result)
        print()
        return 0

    _print_sql(result.executed_sql)
    _render_result(result)
    print()
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="governed_sql",
        description="Governed text-to-SQL demo — no API key required.",
    )
    parser.add_argument("query", nargs="?", help="a plain-language query")
    parser.add_argument("--demo", action="store_true",
                        help="run the scripted demo sequence")
    parser.add_argument("--rebuild-db", action="store_true",
                        help="rebuild factory.db from the seed data and exit")
    parser.add_argument("--no-color", action="store_true",
                        help="disable ANSI colour output")
    return parser


def main(argv: list[str] | None = None) -> int:
    global _USE_COLOR
    # The CLI prints box-drawing/check characters; make sure stdout can carry
    # them even on a legacy (cp1252) Windows console.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):  # pragma: no cover
            pass

    args = _build_parser().parse_args(argv)
    _USE_COLOR = (not args.no_color
                  and os.environ.get("NO_COLOR") is None
                  and sys.stdout.isatty())

    if args.rebuild_db:
        database.bootstrap(force=True)
        print(_green(f"rebuilt {database.config.DB_PATH}"))
        return 0

    database.bootstrap()  # ensure the database exists before the first query

    if args.demo or not args.query:
        if not args.query and not args.demo:
            print(_dim("no query given — running the scripted demo "
                       "(use a quoted query string to run your own)\n"))
        for query in DEMO_QUERIES:
            run_query(query)
        return 0

    return run_query(args.query)


if __name__ == "__main__":
    sys.exit(main())
