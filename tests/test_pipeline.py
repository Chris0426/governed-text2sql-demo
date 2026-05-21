"""End-to-end tests for the governed pipeline."""

import json

import pytest

from governed_sql import database
from governed_sql.pipeline import GovernanceError, execute_template


@pytest.fixture(scope="module", autouse=True)
def _db():
    database.bootstrap()


def run(template_id, args, **kwargs):
    kwargs.setdefault("caller", "tester")
    kwargs.setdefault("request_id", "req-test")
    return execute_template(template_id, args, **kwargs)


def test_allowed_query_returns_rows_and_writes_audit():
    result = run("daily_yield_by_line", {
        "line_id": "L-100", "start_date": "2026-04-01", "end_date": "2026-04-30",
    })
    assert result.decision == "allow"
    assert result.row_count > 0
    assert "recorded_date" in result.columns
    # the audit record exists and is valid JSON
    with open(result.audit_path, encoding="utf-8") as fh:
        last = json.loads(fh.readlines()[-1])
    assert last["audit_id"] == result.audit_id
    assert last["validation"]["decision"] == "allow"
    assert last["parameters"]["values_redacted"][0].startswith("<redacted:")


def test_carve_out_template_is_blocked():
    with pytest.raises(GovernanceError) as exc:
        run("scrap_rate_analysis", {
            "line_id": "L-100", "start_date": "2026-04-01", "end_date": "2026-04-30",
        })
    result = exc.value.result
    assert result.decision == "block"
    assert any(f.rule_id == "carve-out-promotion" for f in result.blocks)
    # the blocked attempt was still audited
    with open(result.audit_path, encoding="utf-8") as fh:
        last = json.loads(fh.readlines()[-1])
    assert last["validation"]["decision"] == "block"


def test_eav_lookup_warns_but_is_allowed():
    result = run("measurement_lookup", {
        "line_id": "L-100", "attribute_name": "temperature_c",
        "start_date": "2026-04-01", "end_date": "2026-04-30",
    })
    assert result.decision == "allow"
    assert any(f.rule_id == "eav-key-predicate" for f in result.warnings)


def test_high_stakes_wording_escalates_to_block():
    with pytest.raises(GovernanceError) as exc:
        run("measurement_lookup", {
            "line_id": "L-100", "attribute_name": "temperature_c",
            "start_date": "2026-04-01", "end_date": "2026-04-30",
        }, high_stakes=True)
    result = exc.value.result
    assert result.decision == "block"
    assert result.escalated is True


def test_bad_parameter_is_blocked_and_audited():
    with pytest.raises(GovernanceError) as exc:
        run("daily_yield_by_line", {
            "line_id": "L-100", "start_date": "nonsense", "end_date": "2026-04-30",
        })
    result = exc.value.result
    assert result.decision == "block"
    assert any(f.rule_id == "parameter-check" for f in result.blocks)


def test_unknown_template_is_blocked():
    with pytest.raises(GovernanceError) as exc:
        run("does_not_exist", {})
    assert any(f.rule_id == "unknown-template" for f in exc.value.result.blocks)
