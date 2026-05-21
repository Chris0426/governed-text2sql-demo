"""Paths and governance constants for the demo.

Everything is resolved relative to the repo root so the project runs from a
fresh clone with no installation step.
"""

from __future__ import annotations

from pathlib import Path

# --- Paths -----------------------------------------------------------------
REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "data"
SCHEMA_PATH = DATA_DIR / "schema.sql"
SEED_PATH = DATA_DIR / "seed.py"
DB_PATH = REPO_ROOT / "factory.db"
TEMPLATES_DIR = REPO_ROOT / "templates"
REGISTRY_PATH = REPO_ROOT / "registry" / "promotion_register.csv"
KNOWLEDGE_DIR = REPO_ROOT / "knowledge"
AUDIT_DIR = REPO_ROOT / "audit_logs"

# --- Target identity -------------------------------------------------------
# In the original system these were a SQL Server instance and database; here a
# single SQLite file stands in (a portability substitution, not a design one).
TARGET_SERVER_ALIAS = "reporting-replica"
TARGET_SERVER = "local-sqlite"
TARGET_DATABASE = "factory.db"
DB_DRIVER = "sqlite3"
MIN_SQLITE_VERSION = (3, 8, 0)

# --- Executor governance limits -------------------------------------------
DEFAULT_ROW_CAP = 100
MAX_ROW_CAP = 1000
DEFAULT_TIMEOUT_MS = 5000

# --- Audit -----------------------------------------------------------------
AUDIT_SCHEMA_VERSION = "1.0"

# --- Validator knobs -------------------------------------------------------
# The attribute-store (EAV) table the `eav-key-predicate` rule watches, and the
# entity-key column a lookup should pin with an equality predicate.
EAV_TABLE = "measurements"
EAV_ENTITY_KEY = "work_order_id"

# Promotion lifecycle, lowest to highest.
PROMOTION_STATUSES = ("prototype", "reviewed", "validated")

# Request wording that escalates `warn` findings to `block` (see governance
# policy: context-sensitive severity).
HIGH_STAKES_KEYWORDS = (
    "halt", "shut down", "shutdown", "stop the line", "stop production",
    "decide", "decision", "production decision", "scrap the", "reject the batch",
    "ship it", "sign off",
)
