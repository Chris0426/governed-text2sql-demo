"""Render a template into final SQL.

Rendering is step 2 of the governed pipeline. It does two safety-critical
things:

* **Value parameters** become driver placeholders (`?`). The value travels
  to SQLite out-of-band and can never be parsed as SQL.
* **Identifier parameters** (e.g. an `ORDER BY` column) cannot be bound, so
  they are checked against a strict identifier regex — and an allow-list when
  the template declares one — then substituted literally.

The validator then runs on the *rendered* string, so what is checked is
exactly what executes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from . import config
from .templates import ParamSpec, Template

# A conservative SQL identifier: a letter/underscore start, then word chars.
IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
PLACEHOLDER_RE = re.compile(r"\{(\w+)\}")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

MAX_TEXT_LEN = 200
MAX_IDENTIFIER_LEN = 64


class ParameterError(Exception):
    """Raised when a supplied parameter fails a type, range, or identifier check."""


@dataclass(frozen=True)
class RenderedSQL:
    sql: str                       # final SQL, value params as `?`
    bind_params: list              # ordered values for the `?` placeholders
    param_values: dict             # name -> resolved value (for the audit record)


def _coerce_value(spec: ParamSpec, raw) -> object:
    """Type- and range-check a `value`-kind parameter."""
    if spec.type == "int":
        try:
            number = int(str(raw).strip())
        except (TypeError, ValueError):
            raise ParameterError(f"parameter {spec.name!r} must be an integer, got {raw!r}")
        if not 1 <= number <= config.MAX_ROW_CAP:
            raise ParameterError(
                f"parameter {spec.name!r} must be between 1 and {config.MAX_ROW_CAP}, "
                f"got {number}"
            )
        return number
    if spec.type == "date":
        text = str(raw).strip()
        if not _DATE_RE.match(text):
            raise ParameterError(
                f"parameter {spec.name!r} must be an ISO date (YYYY-MM-DD), got {raw!r}"
            )
        try:
            datetime.strptime(text, "%Y-%m-%d")
        except ValueError:
            raise ParameterError(f"parameter {spec.name!r} is not a real date: {raw!r}")
        return text
    if spec.type == "text":
        text = str(raw)
        if not 1 <= len(text) <= MAX_TEXT_LEN:
            raise ParameterError(
                f"parameter {spec.name!r} must be 1..{MAX_TEXT_LEN} characters"
            )
        if any(ord(ch) < 32 for ch in text):
            raise ParameterError(f"parameter {spec.name!r} contains control characters")
        return text
    raise ParameterError(f"parameter {spec.name!r} has unsupported type {spec.type!r}")


def _coerce_identifier(spec: ParamSpec, raw) -> str:
    """Validate an `identifier`-kind parameter for literal substitution."""
    text = str(raw).strip()
    if not IDENTIFIER_RE.match(text) or len(text) > MAX_IDENTIFIER_LEN:
        raise ParameterError(
            f"parameter {spec.name!r} is not a valid SQL identifier: {raw!r}"
        )
    if spec.allowed and text not in spec.allowed:
        raise ParameterError(
            f"parameter {spec.name!r}={text!r} is not in the allow-list "
            f"{list(spec.allowed)}"
        )
    return text


def resolve_args(template: Template, args: dict) -> dict:
    """Fill defaults, reject unexpected params, and require all mandatory ones."""
    declared = {p.name for p in template.params}
    unexpected = set(args) - declared
    if unexpected:
        raise ParameterError(f"unexpected parameter(s): {sorted(unexpected)}")
    resolved: dict = {}
    for spec in template.params:
        if spec.name in args and args[spec.name] is not None:
            resolved[spec.name] = args[spec.name]
        elif spec.default is not None:
            resolved[spec.name] = spec.default
        else:
            raise ParameterError(f"missing required parameter {spec.name!r}")
    return resolved


def render(template: Template, args: dict) -> RenderedSQL:
    """Render `template` with `args` into final SQL with bound placeholders."""
    resolved = resolve_args(template, args)

    coerced: dict = {}
    for spec in template.params:
        raw = resolved[spec.name]
        if spec.kind == "identifier":
            coerced[spec.name] = _coerce_identifier(spec, raw)
        else:
            coerced[spec.name] = _coerce_value(spec, raw)

    specs = {p.name: p for p in template.params}
    bind_params: list = []

    def _substitute(match: re.Match) -> str:
        name = match.group(1)
        spec = specs[name]
        if spec.kind == "identifier":
            return coerced[name]                      # literal, already validated
        bind_params.append(coerced[name])             # bound out-of-band
        return "?"

    sql = PLACEHOLDER_RE.sub(_substitute, template.sql_body)
    param_values = {name: str(value) for name, value in coerced.items()}
    return RenderedSQL(sql=sql, bind_params=bind_params, param_values=param_values)
