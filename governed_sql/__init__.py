"""Governed text-to-SQL demo — a template-based, validated, audited query gate.

The package is split into two layers:

* The **governance gate** — `templates`, `renderer`, `validator`, `database`,
  `audit`, `pipeline`. Deterministic, testable, no LLM calls.
* Two **entry points** over that gate — `cli` (no API key needed) and
  `mcp_server` (Model Context Protocol tools for an LLM client).
"""

__version__ = "0.1.0"
