"""The governed execution boundary.

`execute_template()` is the **single** code path that runs SQL. Its pipeline is
fixed (see ARCHITECTURE_NOTES section 4):

    resolve -> render -> build context -> validate -> execute -> audit -> return

Every attempt — allowed or blocked — produces one audit record. A blocked
attempt raises `GovernanceError`; the blocked-attempt audit is written first.
"""

from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from . import audit, config, database
from .renderer import ParameterError, render
from .templates import PromotedTemplate, get_promoted_template
from .validator import Finding, ValidationContext, ValidationResult, validate


def _sql_hash(sql: str) -> str:
    return hashlib.sha256(sql.encode("utf-8")).hexdigest()


def _rel(path: Path) -> str:
    """Show the audit path relative to the repo root when possible."""
    try:
        return str(Path(path).relative_to(config.REPO_ROOT))
    except ValueError:  # pragma: no cover - path outside the repo
        return str(path)


@dataclass
class PipelineResult:
    """The structured outcome of one query attempt."""

    audit_id: str
    decision: str                      # "allow" | "block"
    template_id: str
    template_status: str
    title: str
    executed_sql: str
    columns: list[str]
    rows: list[dict]
    row_count: int
    truncated: bool
    elapsed_ms: float | None
    findings: list[Finding]
    escalated: bool
    ast_parsed: bool
    audit_path: str
    freshness_caveat: str
    error: str | None = None

    @property
    def warnings(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "warn"]

    @property
    def blocks(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "block"]


class GovernanceError(Exception):
    """Raised when the governance gate blocks a query. Carries the result."""

    def __init__(self, result: PipelineResult):
        self.result = result
        blocks = "; ".join(f"[{f.rule_id}] {f.message}" for f in result.blocks)
        super().__init__(f"query blocked by the governance gate: {blocks}")


def _blocked(
    *,
    audit_id: str,
    template_id: str,
    template_status: str,
    title: str,
    findings: list[Finding],
    caller: str,
    request_id: str,
    timeout_ms: int,
    row_cap: int,
    parameters: list[dict],
    executed_sql: str = "",
    generated_sql_hash: str = "",
    executed_sql_hash: str = "",
    carve_out: str = "unknown",
    sme_signed: bool = False,
) -> PipelineResult:
    """Write a blocked-attempt audit record and return the blocked result."""
    validation = ValidationResult(
        decision="block", findings=findings, escalated=False, ast_parsed=False
    )
    record = audit.build_record(
        audit_id=audit_id,
        caller=caller,
        target_database=config.TARGET_DATABASE,
        request_id=request_id,
        template_id=template_id,
        template_status=template_status,
        generated_sql_hash=generated_sql_hash,
        executed_sql_hash=executed_sql_hash,
        parameters=parameters,
        validation=validation,
        row_cap=row_cap,
        timeout_ms=timeout_ms,
        row_count=None,
        truncated=None,
        elapsed_ms=None,
        error=None,
        carve_out=carve_out,
        reviewer_override=False,
        sme_signed=sme_signed,
    )
    path = audit.write_record(record)
    return PipelineResult(
        audit_id=audit_id,
        decision="block",
        template_id=template_id,
        template_status=template_status,
        title=title,
        executed_sql=executed_sql,
        columns=[],
        rows=[],
        row_count=0,
        truncated=False,
        elapsed_ms=None,
        findings=findings,
        escalated=False,
        ast_parsed=False,
        audit_path=_rel(path),
        freshness_caveat="",
    )


def execute_template(
    template_id: str,
    args: dict,
    *,
    caller: str,
    request_id: str,
    high_stakes: bool = False,
    timeout_ms: int = config.DEFAULT_TIMEOUT_MS,
    row_cap: int = config.DEFAULT_ROW_CAP,
    reviewer_override: bool = False,
) -> PipelineResult:
    """Run one query through the governed pipeline.

    Returns a `PipelineResult` on success. Raises `GovernanceError` (with the
    blocked result attached) when the gate blocks the attempt.
    """
    audit_id = audit.new_audit_id()
    row_cap = max(1, min(row_cap, config.MAX_ROW_CAP))

    # 1. Resolve the template from the promotion register.
    promoted: PromotedTemplate | None = get_promoted_template(template_id)
    if promoted is None:
        raise GovernanceError(_blocked(
            audit_id=audit_id, template_id=template_id, template_status="unknown",
            title=template_id,
            findings=[Finding("unknown-template", "block",
                              f"no template {template_id!r} in the promotion register")],
            caller=caller, request_id=request_id, timeout_ms=timeout_ms,
            row_cap=row_cap, parameters=[],
        ))
    template = promoted.template

    # 2. Render the SQL (value params -> `?`, identifier params -> regex-checked).
    try:
        rendered = render(template, args)
    except ParameterError as exc:
        raise GovernanceError(_blocked(
            audit_id=audit_id, template_id=template_id,
            template_status=promoted.status, title=template.title,
            findings=[Finding("parameter-check", "block", str(exc))],
            caller=caller, request_id=request_id, timeout_ms=timeout_ms,
            row_cap=row_cap, parameters=[],
            carve_out=template.carve_out, sme_signed=promoted.sme_signed,
        )) from exc

    parameters = audit.redact_parameters(template, rendered.param_values)
    generated_hash = _sql_hash(rendered.sql)
    executed_hash = _sql_hash(rendered.sql)  # the string passed to the executor

    # 3 + 4. Build the validation context and validate the rendered SQL.
    ctx = ValidationContext(
        rendered_sql=rendered.sql,
        promoted=promoted,
        caller=caller,
        request_id=request_id,
        template_id=template_id,
        template_status=promoted.status,
        target_server=config.TARGET_SERVER,
        target_database=template.target_database,
        timeout_ms=timeout_ms,
        row_cap=row_cap,
        db_driver=config.DB_DRIVER,
        high_stakes=high_stakes,
        generated_sql_hash=generated_hash,
        executed_sql_hash=executed_hash,
        reviewer_override=reviewer_override,
    )
    validation = validate(ctx)

    if validation.decision == "block":
        record = audit.build_record(
            audit_id=audit_id, caller=caller,
            target_database=template.target_database, request_id=request_id,
            template_id=template_id, template_status=promoted.status,
            generated_sql_hash=generated_hash, executed_sql_hash=executed_hash,
            parameters=parameters, validation=validation, row_cap=row_cap,
            timeout_ms=timeout_ms, row_count=None, truncated=None,
            elapsed_ms=None, error=None, carve_out=template.carve_out,
            reviewer_override=reviewer_override, sme_signed=promoted.sme_signed,
        )
        path = audit.write_record(record)
        raise GovernanceError(PipelineResult(
            audit_id=audit_id, decision="block", template_id=template_id,
            template_status=promoted.status, title=template.title,
            executed_sql=rendered.sql, columns=[], rows=[], row_count=0,
            truncated=False, elapsed_ms=None, findings=validation.findings,
            escalated=validation.escalated, ast_parsed=validation.ast_parsed,
            audit_path=_rel(path), freshness_caveat=promoted.register.freshness_caveat,
        ))

    # 5. Execute on a read-only connection.
    error: str | None = None
    columns: list[str] = []
    rows: list[dict] = []
    truncated = False
    elapsed_ms: float | None = None
    try:
        columns, rows, truncated, elapsed_ms = database.execute_readonly(
            rendered.sql, rendered.bind_params, row_cap, timeout_ms
        )
    except sqlite3.Error as exc:
        error = f"{type(exc).__name__}: {exc}"

    # 6. Audit the outcome (success or execution error).
    record = audit.build_record(
        audit_id=audit_id, caller=caller,
        target_database=template.target_database, request_id=request_id,
        template_id=template_id, template_status=promoted.status,
        generated_sql_hash=generated_hash, executed_sql_hash=executed_hash,
        parameters=parameters, validation=validation, row_cap=row_cap,
        timeout_ms=timeout_ms, row_count=len(rows), truncated=truncated,
        elapsed_ms=elapsed_ms, error=error, carve_out=template.carve_out,
        reviewer_override=reviewer_override, sme_signed=promoted.sme_signed,
    )
    path = audit.write_record(record)

    # 7. Return the structured result.
    return PipelineResult(
        audit_id=audit_id, decision="allow", template_id=template_id,
        template_status=promoted.status, title=template.title,
        executed_sql=rendered.sql, columns=columns, rows=rows,
        row_count=len(rows), truncated=truncated, elapsed_ms=elapsed_ms,
        findings=validation.findings, escalated=validation.escalated,
        ast_parsed=validation.ast_parsed, audit_path=_rel(path),
        freshness_caveat=promoted.register.freshness_caveat, error=error,
    )
