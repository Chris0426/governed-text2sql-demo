# Governance policy — the validation pipeline

Every database query in this system passes through a single controlled
execution boundary. There is no other code path that runs SQL.

## Principles

1. **Templates only.** No free-form or ad-hoc SQL. Queries run from
   pre-approved templates in `templates/`.
2. **Read-only.** The database connection is opened read-only. Row caps and a
   statement timeout are always applied by the executor.
3. **Validate the final SQL.** The validator runs on the *rendered* SQL — the
   exact string that will execute — so what is checked is what runs.
4. **Audit everything.** Every attempt, allowed or blocked, produces one
   append-only JSONL audit record.

## The validator — rule families

The validator parses the rendered SQL into an AST (`sqlglot`) and inspects it,
with a regex/text fallback so the hard-safety rules still fire when parsing
fails. If neither path can validate the SQL, the result is `block`.

Each rule produces zero or more findings; each finding is `block` or `warn`.
Any `block` finding blocks the query.

- **A — Structural hard-safety** (`block`): read-only `SELECT` only; no
  dangerous constructs; an explicit row limit is required.
- **B — Request-context completeness** (`block`): caller identity, request ID,
  template ID, template status, target server/database, and a recognised
  driver must all be present; the query timeout must be positive.
- **C — Integrity** (`block`): the SQL that was validated must be byte-identical
  to the SQL that executes — no post-validation rewrite.
- **D — Query-quality heuristics** (`warn`): patterns that are legal but risky,
  e.g. an attribute-store (EAV) lookup not pinned to the entity key.
- **E — Governance / carve-out** (`block`): high-risk query categories may run
  only from a fully promoted, SME-signed template.

## Context-sensitive severity (escalation)

When the request wording signals a **high-stakes** use — deciding whether to
halt a line, scrap output, or make a production decision — every `warn` finding
**escalates to `block`**. The same template can therefore be allowed for a
routine look and blocked when the answer would drive a high-stakes decision.

## Promotion lifecycle

Templates move through `prototype → reviewed → validated`. The promotion
register (`registry/promotion_register.csv`) is the source of truth and records
the approver, dates, SME sign-off, and a freshness caveat.

## Carve-out triggers

A template tagged with a **carve-out trigger** (e.g. `production_decision`)
covers a high-risk query category. The `carve-out-promotion` rule lets it run
only when it is both promoted to `validated` **and** SME-signed in the register.
