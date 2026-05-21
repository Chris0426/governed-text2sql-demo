"""Tests for the SQL renderer — parameter binding and identifier checks."""

import pytest

from governed_sql.renderer import ParameterError, render
from governed_sql.templates import get_promoted_template


def _template(template_id):
    return get_promoted_template(template_id).template


def test_value_params_become_placeholders_in_order():
    rendered = render(_template("daily_yield_by_line"), {
        "line_id": "L-100", "start_date": "2026-04-01", "end_date": "2026-04-30",
    })
    assert "line_id = ?" in rendered.sql
    assert "{" not in rendered.sql
    # binds follow placeholder order: line_id, start_date, end_date, row_limit
    assert rendered.bind_params == ["L-100", "2026-04-01", "2026-04-30", 100]


def test_default_is_applied_for_missing_optional_param():
    rendered = render(_template("daily_yield_by_line"), {
        "line_id": "L-100", "start_date": "2026-04-01", "end_date": "2026-04-30",
    })
    assert rendered.param_values["row_limit"] == "100"


def test_identifier_param_is_substituted_literally():
    rendered = render(_template("work_order_status"), {
        "line_id": "L-100", "status": "complete", "sort_column": "planned_qty",
    })
    assert "ORDER BY planned_qty" in rendered.sql
    # the identifier is NOT a bound placeholder
    assert "planned_qty" not in [str(p) for p in rendered.bind_params]


def test_identifier_injection_attempt_is_rejected():
    with pytest.raises(ParameterError):
        render(_template("work_order_status"), {
            "line_id": "L-100", "status": "complete",
            "sort_column": "planned_qty; DROP TABLE work_orders",
        })


def test_identifier_outside_allow_list_is_rejected():
    with pytest.raises(ParameterError, match="allow-list"):
        render(_template("work_order_status"), {
            "line_id": "L-100", "status": "complete", "sort_column": "product_code",
        })


def test_bad_date_is_rejected():
    with pytest.raises(ParameterError, match="ISO date"):
        render(_template("daily_yield_by_line"), {
            "line_id": "L-100", "start_date": "April 1st", "end_date": "2026-04-30",
        })


def test_int_out_of_range_is_rejected():
    with pytest.raises(ParameterError, match="between 1 and"):
        render(_template("daily_yield_by_line"), {
            "line_id": "L-100", "start_date": "2026-04-01",
            "end_date": "2026-04-30", "row_limit": 999999,
        })


def test_missing_required_param_is_rejected():
    with pytest.raises(ParameterError, match="missing required"):
        render(_template("daily_yield_by_line"), {"line_id": "L-100"})


def test_unexpected_param_is_rejected():
    with pytest.raises(ParameterError, match="unexpected"):
        render(_template("daily_yield_by_line"), {
            "line_id": "L-100", "start_date": "2026-04-01",
            "end_date": "2026-04-30", "surprise": "value",
        })
