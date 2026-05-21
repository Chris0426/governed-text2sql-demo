"""Deterministic, keyword-based template selection — no LLM.

This is what makes the governance story runnable without an API key. It does
*not* try to be clever: it scores a plain-language query against each
template's declared keywords, picks the best match, and pulls obvious
parameters (line codes, dates, statuses) out of the text with regexes.

In the full system an LLM client would do this selection step. Here a simple
matcher stands in so the demo — and its recorded GIF — needs nothing but
Python.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import config
from .templates import load_all_templates

_LINE_RE = re.compile(r"\bL-?\s?(\d{3})\b", re.IGNORECASE)
_WORK_ORDER_RE = re.compile(r"\bWO-?\s?(\d{3,4})\b", re.IGNORECASE)
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")

_STATUS_WORDS = {
    "completed": "complete", "complete": "complete",
    "running": "running", "in progress": "running",
    "planned": "planned", "on hold": "on_hold", "on_hold": "on_hold",
}
_ATTRIBUTE_WORDS = {
    "temperature": "temperature_c", "temp": "temperature_c",
    "pressure": "pressure_kpa",
    "cycle time": "cycle_time_s", "cycle": "cycle_time_s",
}

# Fallbacks so a sparse query still renders. The demo database covers April 2026.
_DEFAULTS = {
    "line_id": "L-100",
    "work_order_id": "WO-1001",
    "status": "complete",
    "attribute_name": "temperature_c",
    "start_date": "2026-04-01",
    "end_date": "2026-04-30",
}


@dataclass
class MatchResult:
    template_id: str
    title: str
    score: int
    matched_keywords: list[str]
    args: dict
    high_stakes: bool


def _extract_args(query: str, param_names: set[str]) -> dict:
    """Pull values for the declared params out of the query text."""
    low = query.lower()
    found: dict = {}

    line = _LINE_RE.search(query)
    if line:
        found["line_id"] = f"L-{line.group(1)}"

    work_order = _WORK_ORDER_RE.search(query)
    if work_order:
        found["work_order_id"] = f"WO-{work_order.group(1)}"

    dates = _DATE_RE.findall(query)
    if dates:
        found["start_date"] = dates[0]
        found["end_date"] = dates[1] if len(dates) > 1 else dates[0]

    for word, value in _STATUS_WORDS.items():
        if word in low:
            found["status"] = value
            break

    for word, value in _ATTRIBUTE_WORDS.items():
        if word in low:
            found["attribute_name"] = value
            break

    # Keep only params this template declares; fall back to a demo default.
    args: dict = {}
    for name in param_names:
        if name in found:
            args[name] = found[name]
        elif name in _DEFAULTS:
            args[name] = _DEFAULTS[name]
        # params with neither (e.g. row_limit, sort_column) use template defaults
    return args


def match(query: str) -> MatchResult | None:
    """Select the best-matching template for `query`, or None if none match."""
    low = query.lower()
    templates = load_all_templates()

    best: MatchResult | None = None
    for template_id in sorted(templates):
        template = templates[template_id]
        hits = [kw for kw in template.keywords if kw in low]
        if not hits:
            continue
        if best is None or len(hits) > best.score:
            param_names = {p.name for p in template.params}
            best = MatchResult(
                template_id=template_id,
                title=template.title,
                score=len(hits),
                matched_keywords=hits,
                args=_extract_args(query, param_names),
                high_stakes=any(k in low for k in config.HIGH_STAKES_KEYWORDS),
            )
    return best
