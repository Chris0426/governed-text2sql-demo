# Governed Text-to-SQL Demo

A small, runnable demonstration of a **governed, template-based text-to-SQL
system** for a manufacturing setting — the kind of tool you give shop-floor
teams for self-service data access *without* letting a language model write and
run arbitrary SQL.

It exposes its tools to an LLM through an **MCP server**, and it ships with a
**no-API-key CLI** so the whole governance story is runnable by anyone with
Python.

> Capability demo, not a product. Everything here — schema, data, templates,
> rules — is synthetic and written from scratch. It re-implements a governance
> *pattern* I designed for a manufacturing text-to-SQL system; no real
> identifiers, schema, or SQL appear in this repo.

![Governed text-to-SQL CLI demo](scripts/demo.gif)

---

## The problem

Manufacturing teams need answers from production data — yield, downtime, scrap —
without filing a ticket for every question. "Text-to-SQL" is the obvious pitch:
ask in plain language, get a query.

But letting an LLM emit free-form SQL against a production-adjacent database is
the wrong default here, for three reasons:

- **Reproducibility.** The same question should give the same query every time.
  A model that re-writes SQL on each call does not.
- **Asymmetric error cost.** A subtly wrong number that *looks* right can drive
  a bad production decision. The cost of a confident wrong answer is far higher
  than the cost of "I can't answer that."
- **Auditability.** When a number gets questioned weeks later, you need to know
  exactly what ran, against what, for whom — every time, including the attempts
  that were refused.

## The solution

Constrain *what can run*, validate *every time*, and record *everything*:

1. **Pre-approved templates.** SQL lives in reviewed `.sql` templates with typed
   parameter slots — never ad-hoc. A **promotion register** tracks each
   template's lifecycle (`prototype → reviewed → validated`) and SME sign-off.
2. **A multi-rule validator.** Every query passes a rule engine that runs on the
   **final rendered SQL** — so what is checked is exactly what executes.
3. **A full audit log.** Every attempt — allowed *or* blocked — writes one
   append-only JSONL record.
4. **One execution boundary.** Exactly one function runs SQL, on a read-only
   connection. There is no other path.

The LLM still does what it is good at — understanding the question and picking a
tool. It just never holds the keys to the database.

## See it run

No API key, no database server — just Python.

```bash
pip install -r requirements.txt
python -m governed_sql --demo
```

Run your own query:

```bash
python -m governed_sql "show daily yield for line L-200 from 2026-04-05 to 2026-04-12"
```

The CLI picks a template with a **deterministic keyword matcher** (no LLM), then
runs the full pipeline — render → validate → execute → audit — printing each
step. `factory.db` is built automatically on first run.

## What the demo shows

The scripted demo (`--demo`) walks five queries that exercise every outcome:

| Query | Outcome | Why |
|---|---|---|
| Daily yield for a line | ✅ allowed | Clean query, validated template |
| Downtime by reason | ✅ allowed | Clean query, validated template |
| Attribute-store measurement lookup | ⚠️ allowed with a warning | EAV lookup not pinned to the entity key |
| *Same lookup*, phrased as a halt-the-line decision | ❌ blocked | High-stakes wording **escalates the warning to a block** |
| Scrap-rate analysis | ❌ blocked | A high-risk **carve-out** template that has not finished promotion |

The last two are the interesting beats. The third and fourth queries hit the
**same template** — the difference is purely the request's wording. The fifth is
*structurally valid SQL* that is blocked anyway, because the template behind it
covers a high-risk category and has not cleared SME sign-off.

## Architecture

### Two layers, kept separate

- **Tool layer — the MCP server.** A small, deterministic set of tools.
  **No LLM calls.** It is the same shape whichever model drives it.
- **Client layer — the LLM.** Lives in the MCP *client*. It reasons and picks
  tools; it never executes SQL itself.

Isolating the governed, testable machinery from the non-deterministic model is
the core design decision.

### The "smart vs dumb" tool split

The MCP server's six tools split along one line:

- **"Dumb" tools** — raw passthrough for knowledge retrieval
  (`list_knowledge_documents`, `get_knowledge_document`). They just hand back
  documents; *how* to retrieve (keyword, BM25, embeddings) is a client choice.
- **"Smart" tools** — they own governance contracts that must not be bypassable
  (`get_object_schema`, `list_templates`, `get_template`, `execute_template`).

Retrieval strategy can move to the client freely; schema, templates, and
execution cannot — they carry the validator and audit guarantees.

### The governed execution boundary

`pipeline.execute_template()` is the only code path that runs SQL:

```
resolve → render → build context → validate → execute → audit → return
```

- **Render** turns `{name}` placeholders into bound `?` parameters; an
  identifier parameter (e.g. an `ORDER BY` column) can't be bound, so it is
  checked against a strict regex and an allow-list, then substituted literally.
- **Validate** runs on the rendered string. A blocked query is audited, then the
  pipeline raises — it never reaches execution.
- **Execute** runs on a read-only connection with a row cap and a statement
  timeout.

### The validator — rule families

The validator parses the SQL to an AST (`sqlglot`) with a regex/text fallback,
so the hard-safety rules still fire if parsing fails. If neither path can
validate the SQL, the result is `block` — never a silent pass.

| Family | Severity | Examples |
|---|---|---|
| **A — structural hard-safety** | block | read-only `SELECT` only; no statement stacking / `ATTACH` / `PRAGMA`; an explicit `LIMIT` is required |
| **B — request-context** | block | caller, request ID, template ID/status, target server/database, recognised driver, positive timeout |
| **C — integrity** | block | the validated SQL must be byte-identical to the executed SQL — no post-validation rewrite |
| **D — query-quality** | warn | risky-but-legal patterns, e.g. an attribute-store (EAV) lookup not pinned to the entity key |
| **E — governance / carve-out** | block | a high-risk carve-out template may run only when `validated` **and** SME-signed |

**Context-sensitive severity.** When the request wording signals a high-stakes
use — halting a line, scrapping output, a production decision — every `warn`
escalates to `block`. The same template can be fine for a routine look and
refused when the answer would drive a costly decision.

### The audit record

One append-only JSONL record per attempt, rotated daily
(`audit_logs/YYYY-MM/YYYY-MM-DD.jsonl`). Each record groups: origin, target,
request, SQL-integrity hashes, parameters (**values redacted**), the validation
decision and findings, limits, outcome, and governance sign-off — plus a
sortable `audit_id` and an `audit_schema_version`.

## The MCP server

The CLI is the runnable story; the **MCP server is the faithful artifact**.
Start it over stdio:

```bash
python -m governed_sql.mcp_server
```

Point an MCP client (e.g. Claude Desktop) at it and the model can list
knowledge documents, inspect schema, browse templates, and execute one — always
through the same governed boundary and audit log. Example client config:

```json
{
  "mcpServers": {
    "governed-text2sql": {
      "command": "python",
      "args": ["-m", "governed_sql.mcp_server"],
      "cwd": "/path/to/governed-text2sql-demo"
    }
  }
}
```

## Repository layout

```
governed_sql/      The governance gate + the CLI and MCP entry points
templates/         Pre-approved SQL templates (.sql, with metadata headers)
registry/          promotion_register.csv — the template lifecycle source of truth
knowledge/         Markdown docs served by the "dumb" knowledge tools
data/              schema.sql + seed.py (deterministic synthetic data)
tests/             pytest suite — renderer, validator, full pipeline
scripts/           render_gif.py — regenerates the demo GIF (Pillow)
```

## Notes on scope

- **SQLite** stands in for a SQL Server reporting replica — a portability
  substitution so the demo runs from a clone with no server. The architecture
  is unchanged.
- The validator here implements a representative subset of rules — enough to
  make the governance pattern legible, not an exhaustive policy set.
- No metrics, no adoption claims. This repo demonstrates only what its own code
  does.

## Author

Kai Chun (Chris) Chang

## License

MIT © 2026 Kai Chun (Chris) Chang — see [LICENSE](LICENSE).
