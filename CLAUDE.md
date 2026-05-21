# CLAUDE.md

Guidance for Claude Code when working in this repository.

## What this is

A small, self-contained **governed text-to-SQL demo** for a synthetic
manufacturing domain. It is a portfolio piece: the working code is the point.
Scope is this demo only — keep it small and readable.

## Architecture

Two layers, kept strictly separate:

- **The governance gate** — deterministic, testable, no LLM calls. Everything
  in `governed_sql/` except the two entry points.
- **Entry points** over that gate — `cli.py` (no API key) and `mcp_server.py`
  (MCP tools for an LLM client).

There is exactly **one** code path that runs SQL: `pipeline.execute_template()`.
Its fixed pipeline is `resolve → render → validate → execute → audit → return`.

Module map (`governed_sql/`):

| Module | Role |
|---|---|
| `config.py` | Paths and governance constants |
| `templates.py` | Load `.sql` templates + the promotion register CSV |
| `renderer.py` | Render templates: value params → `?`, identifier params → regex-checked |
| `validator.py` | Rule engine (families A–E) over the rendered SQL |
| `database.py` | Bootstrap + read-only execution |
| `audit.py` | Append-only JSONL audit records |
| `pipeline.py` | The single governed execution boundary |
| `matcher.py` | Deterministic keyword → template selection (no LLM) |
| `cli.py` | The no-API-key CLI entry point |
| `mcp_server.py` | The MCP server entry point |

## Commands

```bash
python data/seed.py                 # (re)build factory.db
python -m governed_sql --demo       # run the scripted CLI demo
python -m governed_sql "<query>"    # run one plain-language query
python -m pytest tests -q           # run the test suite
python -m governed_sql.mcp_server   # start the MCP server (stdio)
```

`factory.db` is generated and git-ignored; it is auto-built on first use.

## Conventions

- Pure standard library plus `sqlglot` (validator) and `mcp` (server only).
- The validator runs on the **final rendered SQL**. New rules go in
  `validator.py` grouped by family; each returns `Finding`s.
- Every query attempt — allowed or blocked — must produce one audit record.
- All data is synthetic. Never add real identifiers, schemas, or SQL.
- `BRIEF.md` and `ARCHITECTURE_NOTES.md` are local-only working docs and are
  git-ignored — do not publish them.
