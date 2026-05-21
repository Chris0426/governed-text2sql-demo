"""Tests for the validator — one or more per rule family (A-E) plus escalation."""

from governed_sql import config
from governed_sql.templates import get_promoted_template
from governed_sql.validator import ValidationContext, validate

SAFE_SQL = "SELECT recorded_date FROM yield_records WHERE line_id = ? LIMIT 100"


def make_ctx(sql, promoted=None, **overrides):
    promoted = promoted or get_promoted_template("daily_yield_by_line")
    fields = dict(
        rendered_sql=sql,
        promoted=promoted,
        caller="tester",
        request_id="req-test",
        template_id=promoted.template_id,
        template_status=promoted.status,
        target_server=config.TARGET_SERVER,
        target_database="factory.db",
        timeout_ms=5000,
        row_cap=100,
        db_driver="sqlite3",
        high_stakes=False,
        generated_sql_hash="hash-x",
        executed_sql_hash="hash-x",
        reviewer_override=False,
    )
    fields.update(overrides)
    return ValidationContext(**fields)


def rule_ids(result):
    return {f.rule_id for f in result.findings}


def test_clean_query_is_allowed():
    result = validate(make_ctx(SAFE_SQL))
    assert result.decision == "allow"
    assert result.findings == []


# --- Family A: structural hard-safety -------------------------------------

def test_a_non_select_is_blocked():
    result = validate(make_ctx("DELETE FROM yield_records WHERE line_id = ?"))
    assert result.decision == "block"
    assert "read-only-select" in rule_ids(result)


def test_a_statement_stacking_is_blocked():
    result = validate(make_ctx("SELECT 1 AS a LIMIT 1; SELECT 2 AS b"))
    assert result.decision == "block"
    assert "no-dangerous-constructs" in rule_ids(result)


def test_a_dangerous_construct_is_blocked():
    result = validate(make_ctx("SELECT 1 AS a LIMIT 1; ATTACH DATABASE 'x' AS y"))
    assert result.decision == "block"
    assert "no-dangerous-constructs" in rule_ids(result)


def test_a_missing_row_limit_is_blocked():
    result = validate(make_ctx("SELECT recorded_date FROM yield_records"))
    assert result.decision == "block"
    assert "explicit-row-limit" in rule_ids(result)


# --- Family B: request-context completeness -------------------------------

def test_b_missing_caller_is_blocked():
    result = validate(make_ctx(SAFE_SQL, caller=""))
    assert result.decision == "block"
    assert "request-context-complete" in rule_ids(result)


def test_b_non_positive_timeout_is_blocked():
    result = validate(make_ctx(SAFE_SQL, timeout_ms=0))
    assert result.decision == "block"
    assert "positive-timeout" in rule_ids(result)


# --- Family C: integrity ---------------------------------------------------

def test_c_hash_mismatch_is_blocked():
    result = validate(make_ctx(SAFE_SQL, generated_sql_hash="a", executed_sql_hash="b"))
    assert result.decision == "block"
    assert "sql-integrity" in rule_ids(result)


# --- Family D: query-quality heuristics -----------------------------------

def test_d_eav_lookup_without_entity_key_warns():
    sql = "SELECT attribute_value FROM measurements WHERE line_id = ? LIMIT 50"
    result = validate(make_ctx(sql))
    assert result.decision == "allow"          # warn only
    assert "eav-key-predicate" in rule_ids(result)


def test_d_eav_lookup_pinned_by_entity_key_is_clean():
    sql = "SELECT attribute_value FROM measurements WHERE work_order_id = ? LIMIT 50"
    result = validate(make_ctx(sql))
    assert "eav-key-predicate" not in rule_ids(result)


# --- Family E: governance / carve-out -------------------------------------

def test_e_unpromoted_carve_out_template_is_blocked():
    promoted = get_promoted_template("scrap_rate_analysis")
    result = validate(make_ctx(SAFE_SQL, promoted=promoted))
    assert result.decision == "block"
    assert "carve-out-promotion" in rule_ids(result)


# --- Escalation: context-sensitive severity -------------------------------

def test_high_stakes_escalates_warn_to_block():
    sql = "SELECT attribute_value FROM measurements WHERE line_id = ? LIMIT 50"
    result = validate(make_ctx(sql, high_stakes=True))
    assert result.decision == "block"
    assert result.escalated is True
    eav = next(f for f in result.findings if f.rule_id == "eav-key-predicate")
    assert eav.severity == "block" and eav.escalated is True
