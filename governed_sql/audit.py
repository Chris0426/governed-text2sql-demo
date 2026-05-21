"""Append-only audit log.

Every query attempt — allowed or blocked — produces exactly one JSONL record.
Files rotate daily: `audit_logs/YYYY-MM/YYYY-MM-DD.jsonl`.

Parameter *values* are redacted: the audit keeps names and types but never the
literal values, so the log itself cannot leak query inputs.
"""

from __future__ import annotations

import json
import secrets
import socket
from datetime import datetime, timezone
from pathlib import Path

from . import config
from .templates import Template
from .validator import ValidationResult

_CLIENT_HOST = socket.gethostname()


def new_audit_id() -> str:
    """A sortable audit ID: compact UTC timestamp + a short random suffix."""
    now = datetime.now(timezone.utc)
    return now.strftime("%Y%m%dT%H%M%S%f") + "-" + secrets.token_hex(2)


def redact_parameters(template: Template, param_values: dict) -> list[dict]:
    """Return parameter names with their values redacted (type label kept)."""
    redacted: list[dict] = []
    for name, _value in param_values.items():
        spec = template.param(name)
        type_label = spec.type if spec else "unknown"
        redacted.append({"name": name, "value": f"<redacted:{type_label}>"})
    return redacted


def build_record(
    *,
    audit_id: str,
    caller: str,
    target_database: str,
    request_id: str,
    template_id: str,
    template_status: str,
    generated_sql_hash: str,
    executed_sql_hash: str,
    parameters: list[dict],
    validation: ValidationResult,
    row_cap: int,
    timeout_ms: int,
    row_count: int | None,
    truncated: bool | None,
    elapsed_ms: float | None,
    error: str | None,
    carve_out: str,
    reviewer_override: bool,
    sme_signed: bool,
) -> dict:
    """Assemble one grouped audit record (see ARCHITECTURE_NOTES section 7)."""
    return {
        "audit_id": audit_id,
        "audit_schema_version": config.AUDIT_SCHEMA_VERSION,
        "origin": {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "caller": caller,
            "client_host": _CLIENT_HOST,
        },
        "target": {
            "server_alias": config.TARGET_SERVER_ALIAS,
            "server": config.TARGET_SERVER,
            "database": target_database,
        },
        "request": {
            "request_id": request_id,
            "template_id": template_id,
            "template_status": template_status,
        },
        "sql_integrity": {
            "generated_sql_hash": generated_sql_hash,
            "executed_sql_hash": executed_sql_hash,
        },
        "parameters": {
            "names": [p["name"] for p in parameters],
            "values_redacted": [p["value"] for p in parameters],
        },
        "validation": {
            "decision": validation.decision,
            "escalated": validation.escalated,
            "ast_parsed": validation.ast_parsed,
            "findings": [f.as_dict() for f in validation.findings],
        },
        "limits": {"row_cap": row_cap, "timeout_ms": timeout_ms},
        "outcome": {
            "row_count": row_count,
            "truncated": truncated,
            "elapsed_ms": elapsed_ms,
            "error": error,
        },
        "governance": {
            "carve_out": carve_out,
            "reviewer_override": reviewer_override,
            "sme_signed": sme_signed,
        },
        "extensions": {},
    }


def _audit_path(now: datetime) -> Path:
    return config.AUDIT_DIR / now.strftime("%Y-%m") / now.strftime("%Y-%m-%d.jsonl")


def write_record(record: dict) -> Path:
    """Append `record` as one JSONL line; return the file it landed in."""
    path = _audit_path(datetime.now(timezone.utc))
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, separators=(",", ":")) + "\n")
    return path
