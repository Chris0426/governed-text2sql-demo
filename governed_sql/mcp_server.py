"""MCP server — the faithful artifact.

This is the tool layer. It exposes a small, deterministic set of tools to an
MCP *client* (e.g. Claude Desktop). It contains **no LLM calls**: the client
reasons and picks tools; the server just runs governed, testable machinery.

The tool surface is deliberately split (see ARCHITECTURE_NOTES section 3):

* **"Dumb" tools** — raw passthrough for knowledge retrieval. The server does
  not pick a retrieval strategy; that is a client concern.
    - list_knowledge_documents
    - get_knowledge_document
* **"Smart" tools** — they own governance contracts that must not be
  bypassable.
    - get_object_schema
    - list_templates
    - get_template
    - execute_template   (the governed execution boundary)

Run it with:  python -m governed_sql.mcp_server
"""

from __future__ import annotations

import secrets
from datetime import datetime, timezone

from mcp.server.fastmcp import FastMCP

from . import config, database
from .pipeline import GovernanceError, PipelineResult
from .pipeline import execute_template as run_pipeline
from .templates import load_promoted_templates

mcp = FastMCP("governed-text2sql")


# --- "Dumb" tools: knowledge retrieval passthrough -------------------------

@mcp.tool()
def list_knowledge_documents() -> list[dict]:
    """List knowledge-base documents with metadata (path, type, size, summary).

    Raw passthrough: this tool does not rank or search documents — choosing a
    retrieval strategy is the client's job.
    """
    docs: list[dict] = []
    for path in sorted(config.KNOWLEDGE_DIR.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        summary = next(
            (ln.lstrip("# ").strip() for ln in text.splitlines() if ln.strip()),
            "",
        )
        stat = path.stat()
        docs.append({
            "name": path.stem,
            "path": str(path.relative_to(config.REPO_ROOT)),
            "type": "markdown",
            "size_bytes": stat.st_size,
            "modified": datetime.fromtimestamp(
                stat.st_mtime, tz=timezone.utc).isoformat(),
            "summary": summary,
        })
    return docs


@mcp.tool()
def get_knowledge_document(name: str) -> str:
    """Return the full text of one knowledge-base document by name (its stem)."""
    path = config.KNOWLEDGE_DIR / f"{name}.md"
    if not path.is_file():
        raise ValueError(f"unknown knowledge document: {name!r}")
    return path.read_text(encoding="utf-8")


# --- "Smart" tools: schema, templates, governed execution ------------------

@mcp.tool()
def get_object_schema(table_name: str) -> dict:
    """Return the column schema for one database table."""
    return database.get_table_schema(table_name)


@mcp.tool()
def list_templates(status: str | None = None) -> list[dict]:
    """List pre-approved templates from the promotion register.

    Optionally filter by lifecycle status: prototype, reviewed, or validated.
    """
    rows: list[dict] = []
    for promoted in load_promoted_templates().values():
        if status is not None and promoted.status != status:
            continue
        rows.append({
            "template_id": promoted.template_id,
            "title": promoted.template.title,
            "status": promoted.status,
            "carve_out": promoted.carve_out_trigger,
            "sme_signed": promoted.sme_signed,
        })
    return rows


@mcp.tool()
def get_template(template_id: str) -> dict:
    """Return one template: SQL body, parameters, target DB, promotion status."""
    promoted = load_promoted_templates().get(template_id)
    if promoted is None:
        raise ValueError(f"unknown template: {template_id!r}")
    tmpl, reg = promoted.template, promoted.register
    return {
        "template_id": tmpl.template_id,
        "title": tmpl.title,
        "target_database": tmpl.target_database,
        "carve_out": tmpl.carve_out,
        "status": promoted.status,
        "sme_signed": promoted.sme_signed,
        "sql_body": tmpl.sql_body,
        "parameters": [
            {"name": p.name, "kind": p.kind, "type": p.type,
             "required": p.required, "default": p.default,
             "allowed": list(p.allowed)}
            for p in tmpl.params
        ],
        "register": {
            "approver": reg.approver,
            "approved_at": reg.approved_at,
            "benchmark_id": reg.benchmark_id,
            "freshness_caveat": reg.freshness_caveat,
            "notes": reg.notes,
        },
    }


def _result_to_dict(result: PipelineResult) -> dict:
    return {
        "decision": result.decision,
        "audit_id": result.audit_id,
        "template_id": result.template_id,
        "executed_sql": result.executed_sql,
        "columns": result.columns,
        "rows": result.rows,
        "row_count": result.row_count,
        "truncated": result.truncated,
        "elapsed_ms": result.elapsed_ms,
        "escalated": result.escalated,
        "findings": [f.as_dict() for f in result.findings],
        "freshness_caveat": result.freshness_caveat,
        "error": result.error,
    }


@mcp.tool()
def execute_template(
    template_id: str,
    parameters: dict | None = None,
    caller: str = "mcp-client",
    request_id: str | None = None,
    high_stakes: bool = False,
) -> dict:
    """Execute a template through the governed pipeline (the execution boundary).

    Runs render -> validate -> execute -> audit. Returns a structured result;
    a blocked attempt comes back with `decision = "block"` and the findings
    that blocked it (it does not raise).
    """
    request_id = request_id or "mcp-" + secrets.token_hex(4)
    try:
        result = run_pipeline(
            template_id, parameters or {},
            caller=caller, request_id=request_id, high_stakes=high_stakes,
        )
    except GovernanceError as exc:
        return _result_to_dict(exc.result)
    return _result_to_dict(result)


if __name__ == "__main__":
    database.bootstrap()
    mcp.run()
