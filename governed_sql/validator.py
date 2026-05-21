"""The validator — the governance gate's rule engine.

The validator runs on the **final rendered SQL**, so what is checked is exactly
what would execute. It parses the SQL into an AST (`sqlglot`) and inspects it,
with a regex/text fallback so the hard-safety rules still fire when parsing
fails. If neither path can validate the SQL, the result is `block`.

Rules are grouped into families (see `knowledge/governance-policy.md`):

* A — structural hard-safety   (block)
* B — request-context          (block)
* C — integrity                (block)
* D — query-quality heuristics (warn)
* E — governance / carve-out   (block)

Each rule returns zero or more `Finding`s. Any `block` finding blocks the
query. When the request is flagged high-stakes, `warn` findings escalate to
`block` (context-sensitive severity).
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

from . import config
from .templates import PromotedTemplate

try:  # AST parsing is best-effort; the rules degrade to a text fallback.
    import sqlglot
    from sqlglot import expressions as exp
except ImportError:  # pragma: no cover - sqlglot is a declared dependency
    sqlglot = None
    exp = None

_WRITE_KEYWORDS = (
    "INSERT", "UPDATE", "DELETE", "DROP", "ALTER",
    "CREATE", "TRUNCATE", "MERGE", "GRANT", "REVOKE",
)
_DANGEROUS_PATTERNS = (
    r"\bATTACH\b", r"\bDETACH\b", r"\bPRAGMA\b", r"\bVACUUM\b",
    r"\bxp_\w+", r"\bsp_oa\w+", r"\bOPENROWSET\b", r"\bOPENQUERY\b",
    r"\bOPENDATASOURCE\b", r"\bOPENXML\b", r"\bBULK\s+INSERT\b",
    r"\bINTO\s+OUTFILE\b", r"\bLOAD_FILE\b", r"\bLOAD\s+DATA\b",
)


@dataclass
class Finding:
    """One validator result. `severity` is `block` or `warn`."""

    rule_id: str
    severity: str
    message: str
    escalated: bool = False        # set when a warn was escalated to block

    def as_dict(self) -> dict:
        return {
            "rule_id": self.rule_id,
            "severity": self.severity,
            "message": self.message,
            "escalated": self.escalated,
        }


@dataclass(frozen=True)
class ValidationContext:
    """Everything the rules inspect: the rendered SQL plus request context."""

    rendered_sql: str
    promoted: PromotedTemplate
    caller: str
    request_id: str
    template_id: str
    template_status: str
    target_server: str
    target_database: str
    timeout_ms: int
    row_cap: int
    db_driver: str
    high_stakes: bool
    generated_sql_hash: str
    executed_sql_hash: str
    reviewer_override: bool = False


@dataclass
class ValidationResult:
    decision: str                  # "allow" | "block"
    findings: list[Finding]
    escalated: bool
    ast_parsed: bool

    @property
    def warnings(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "warn"]

    @property
    def blocks(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "block"]


# --- Text helpers ----------------------------------------------------------

def _strip_comments(sql: str) -> str:
    sql = re.sub(r"--[^\n]*", " ", sql)
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.DOTALL)
    return sql


def _leading_keyword(sql: str) -> str:
    match = re.match(r"\s*(\w+)", _strip_comments(sql))
    return match.group(1).upper() if match else ""


def _parse(sql: str):
    """Parse SQL into a sqlglot AST, or return None if it cannot be parsed."""
    if sqlglot is None:
        return None
    try:
        return sqlglot.parse_one(sql, dialect="sqlite")
    except Exception:
        return None


# --- Family A: structural hard-safety -------------------------------------

def _rule_read_only_select(ctx: ValidationContext, ast) -> list[Finding]:
    findings: list[Finding] = []
    sql = ctx.rendered_sql

    leading = _leading_keyword(sql)
    if leading not in ("SELECT", "WITH"):
        findings.append(Finding(
            "read-only-select", "block",
            f"statement must be a read-only SELECT; leading keyword is "
            f"{leading or '(empty)'}",
        ))

    if ast is not None:
        write = ast.find(exp.Insert, exp.Update, exp.Delete,
                         exp.Create, exp.Drop, exp.Alter, exp.Merge)
        if write is not None:
            findings.append(Finding(
                "read-only-select", "block",
                f"AST contains a non-SELECT statement node "
                f"({type(write).__name__})",
            ))
    else:  # text fallback when parsing failed
        hits = sorted({
            kw for kw in _WRITE_KEYWORDS
            if re.search(rf"\b{kw}\b", sql, re.IGNORECASE)
        })
        if hits:
            findings.append(Finding(
                "read-only-select", "block",
                f"text fallback found write/DDL keyword(s): {hits}",
            ))
    return findings


def _rule_no_dangerous_constructs(ctx: ValidationContext, ast) -> list[Finding]:
    findings: list[Finding] = []
    sql = ctx.rendered_sql
    bare = _strip_comments(sql).strip().rstrip(";").strip()
    if ";" in bare:
        findings.append(Finding(
            "no-dangerous-constructs", "block",
            "multiple statements detected (statement stacking is not allowed)",
        ))
    for pattern in _DANGEROUS_PATTERNS:
        if re.search(pattern, sql, re.IGNORECASE):
            findings.append(Finding(
                "no-dangerous-constructs", "block",
                f"dangerous construct matched pattern {pattern}",
            ))
    return findings


def _rule_explicit_row_limit(ctx: ValidationContext, ast) -> list[Finding]:
    if ast is not None:
        has_limit = ast.args.get("limit") is not None
    else:
        has_limit = re.search(r"\bLIMIT\b\s+\S", ctx.rendered_sql, re.IGNORECASE) is not None
    if not has_limit:
        return [Finding(
            "explicit-row-limit", "block",
            "every SELECT must carry an explicit LIMIT clause",
        )]
    return []


# --- Family B: request-context completeness -------------------------------

def _rule_request_context(ctx: ValidationContext, ast) -> list[Finding]:
    findings: list[Finding] = []
    required = {
        "caller": ctx.caller,
        "request_id": ctx.request_id,
        "template_id": ctx.template_id,
        "template_status": ctx.template_status,
        "target_server": ctx.target_server,
        "target_database": ctx.target_database,
    }
    for name, value in required.items():
        if not str(value).strip():
            findings.append(Finding(
                "request-context-complete", "block",
                f"request context is missing {name!r}",
            ))
    if ctx.db_driver != config.DB_DRIVER:
        findings.append(Finding(
            "request-context-complete", "block",
            f"unrecognised database driver {ctx.db_driver!r}",
        ))
    elif sqlite3.sqlite_version_info < config.MIN_SQLITE_VERSION:
        findings.append(Finding(
            "request-context-complete", "block",
            f"driver below minimum version {config.MIN_SQLITE_VERSION}",
        ))
    return findings


def _rule_positive_timeout(ctx: ValidationContext, ast) -> list[Finding]:
    if not isinstance(ctx.timeout_ms, int) or ctx.timeout_ms <= 0:
        return [Finding(
            "positive-timeout", "block",
            f"query timeout must be a positive number of ms, got {ctx.timeout_ms!r}",
        )]
    return []


# --- Family C: integrity ---------------------------------------------------

def _rule_sql_integrity(ctx: ValidationContext, ast) -> list[Finding]:
    # The validator runs on the rendered SQL; the executor independently
    # hashes the literal string it is about to run. They must be identical:
    # no code may rewrite the SQL between validation and execution.
    if ctx.generated_sql_hash == ctx.executed_sql_hash:
        return []
    severity = "warn" if ctx.reviewer_override else "block"
    return [Finding(
        "sql-integrity", severity,
        "validated-SQL hash does not match executed-SQL hash "
        "(post-validation rewrite detected)",
    )]


# --- Family D: query-quality heuristics -----------------------------------

def _rule_eav_key_predicate(ctx: ValidationContext, ast) -> list[Finding]:
    table = config.EAV_TABLE
    key = config.EAV_ENTITY_KEY

    if ast is not None:
        uses_eav = any(
            (t.name or "").lower() == table for t in ast.find_all(exp.Table)
        )
        if not uses_eav:
            return []
        pinned = any(
            isinstance(col, exp.Column) and (col.name or "").lower() == key
            for eq in ast.find_all(exp.EQ)
            for col in (eq.left, eq.right)
        )
    else:  # text fallback
        if not re.search(rf"\b{table}\b", ctx.rendered_sql, re.IGNORECASE):
            return []
        pinned = re.search(rf"\b{key}\b\s*=", ctx.rendered_sql, re.IGNORECASE) is not None

    if not pinned:
        return [Finding(
            "eav-key-predicate", "warn",
            f"lookup on attribute store {table!r} is not pinned by an equality "
            f"predicate on the entity key {key!r}; it may scan the whole store",
        )]
    return []


# --- Family E: governance / carve-out -------------------------------------

def _rule_carve_out_promotion(ctx: ValidationContext, ast) -> list[Finding]:
    promoted = ctx.promoted
    if not promoted.is_carve_out:
        return []
    problems = []
    if promoted.status != "validated":
        problems.append(f"status is {promoted.status!r}, not 'validated'")
    if not promoted.sme_signed:
        problems.append("template is not SME-signed")
    if problems:
        return [Finding(
            "carve-out-promotion", "block",
            f"carve-out template (trigger {promoted.carve_out_trigger!r}) may "
            f"run only when fully promoted: {'; '.join(problems)}",
        )]
    return []


# Rules that need the request context only — run before parsing.
_CONTEXT_RULES = (_rule_request_context, _rule_positive_timeout)
# Rules that inspect the SQL (AST or text fallback).
_SQL_RULES = (
    _rule_read_only_select,
    _rule_no_dangerous_constructs,
    _rule_explicit_row_limit,
    _rule_sql_integrity,
    _rule_eav_key_predicate,
    _rule_carve_out_promotion,
)


def validate(ctx: ValidationContext) -> ValidationResult:
    """Run every rule over `ctx` and return the aggregated decision."""
    findings: list[Finding] = []

    for rule in _CONTEXT_RULES:
        findings.extend(rule(ctx, None))

    ast = _parse(ctx.rendered_sql)
    if ast is None:
        findings.append(Finding(
            "parser-fallback", "warn",
            "SQL could not be parsed into an AST; structural rules ran in "
            "text-fallback mode",
        ))
    for rule in _SQL_RULES:
        findings.extend(rule(ctx, ast))

    escalated = False
    if ctx.high_stakes:
        for finding in findings:
            if finding.severity == "warn":
                finding.severity = "block"
                finding.escalated = True
                finding.message += "  [escalated: high-stakes request]"
                escalated = True

    decision = "block" if any(f.severity == "block" for f in findings) else "allow"
    return ValidationResult(
        decision=decision,
        findings=findings,
        escalated=escalated,
        ast_parsed=ast is not None,
    )
