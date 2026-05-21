"""Database access — bootstrap and read-only execution.

The connection is opened **read-only**; the executor always applies a row cap
and a wall-clock statement timeout. This is the only module that talks to
SQLite.

A note on the portability substitution: the original system ran against a SQL
Server reporting replica with a low-isolation read mode (`READ UNCOMMITTED`) so
reporting never blocked production writers. Here a single read-only SQLite file
stands in — `mode=ro` is the equivalent "cannot write, cannot disturb writers"
guarantee.
"""

from __future__ import annotations

import importlib.util
import re
import sqlite3
import time

from . import config

_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def bootstrap(force: bool = False) -> None:
    """Build `factory.db` from `data/seed.py` if it does not exist yet."""
    if config.DB_PATH.exists() and not force:
        return
    spec = importlib.util.spec_from_file_location("_seed", config.SEED_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.build(force=True)


def _read_only_connection() -> sqlite3.Connection:
    bootstrap()
    uri = f"{config.DB_PATH.as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def execute_readonly(
    sql: str,
    params: list,
    row_cap: int,
    timeout_ms: int,
) -> tuple[list[str], list[dict], bool, float]:
    """Run `sql` read-only.

    Fetches `row_cap + 1` rows so truncation can be detected, and aborts the
    query if it runs past `timeout_ms`. Returns
    `(columns, rows, truncated, elapsed_ms)`.
    """
    conn = _read_only_connection()
    deadline = time.monotonic() + timeout_ms / 1000.0
    conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 2000)

    start = time.perf_counter()
    try:
        cursor = conn.execute(sql, params)
        columns = [d[0] for d in cursor.description] if cursor.description else []
        fetched = cursor.fetchmany(row_cap + 1)
    finally:
        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        conn.close()

    truncated = len(fetched) > row_cap
    rows = [dict(row) for row in fetched[:row_cap]]
    return columns, rows, truncated, elapsed_ms


def get_table_schema(table_name: str) -> dict:
    """Return column metadata for one table (used by the MCP schema tool)."""
    if not _IDENTIFIER_RE.match(table_name):
        raise ValueError(f"invalid table name: {table_name!r}")
    conn = _read_only_connection()
    try:
        info = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
        if not info:
            raise ValueError(f"unknown table: {table_name!r}")
        columns = [
            {
                "name": row["name"],
                "type": row["type"],
                "not_null": bool(row["notnull"]),
                "primary_key": bool(row["pk"]),
            }
            for row in info
        ]
    finally:
        conn.close()
    return {"object_type": "table", "table_name": table_name, "columns": columns}
