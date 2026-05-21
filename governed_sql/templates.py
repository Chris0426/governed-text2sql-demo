"""Load SQL templates and the promotion register.

A template is a `.sql` file with a `-- key: value` metadata header and `{name}`
placeholders in the body. The promotion register (a CSV) is the source of truth
for each template's lifecycle status and SME sign-off.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path

from . import config

PLACEHOLDER_RE = re.compile(r"\{(\w+)\}")
_METADATA_KEYS = {"title", "target_database", "carve_out", "keywords", "param"}


class TemplateError(Exception):
    """Raised when a template file or the register is malformed."""


@dataclass(frozen=True)
class ParamSpec:
    """One template parameter, declared by a `-- param:` header line."""

    name: str
    kind: str                       # "value" | "identifier"
    type: str                       # value: "int" | "date" | "text"
    default: str | None = None
    allowed: tuple[str, ...] = ()

    @property
    def required(self) -> bool:
        return self.default is None


@dataclass(frozen=True)
class Template:
    """A pre-approved SQL template plus the metadata from its header."""

    template_id: str
    title: str
    target_database: str
    carve_out: str
    keywords: tuple[str, ...]
    params: tuple[ParamSpec, ...]
    sql_body: str
    path: Path

    def param(self, name: str) -> ParamSpec | None:
        return next((p for p in self.params if p.name == name), None)


@dataclass(frozen=True)
class RegisterEntry:
    """One row of the promotion register."""

    template_id: str
    source_path: str
    status: str
    approver: str
    approved_at: str
    sme_role: str
    sme_name: str
    sme_signed_at: str
    benchmark_id: str
    validator_passed: str
    freshness_caveat: str
    last_drift_check: str
    notes: str


@dataclass(frozen=True)
class PromotedTemplate:
    """A template joined to its promotion-register entry."""

    template: Template
    register: RegisterEntry

    @property
    def template_id(self) -> str:
        return self.template.template_id

    @property
    def status(self) -> str:
        return self.register.status

    @property
    def is_carve_out(self) -> bool:
        return self.template.carve_out not in ("", "none")

    @property
    def carve_out_trigger(self) -> str:
        return self.template.carve_out

    @property
    def sme_signed(self) -> bool:
        return bool(self.register.sme_signed_at.strip())


# --- Template files --------------------------------------------------------

def _parse_param_line(raw: str, source: str) -> ParamSpec:
    parts = [p.strip() for p in raw.split("|")]
    if len(parts) < 3:
        raise TemplateError(f"{source}: malformed param line: {raw!r}")
    name, kind, ptype = parts[0], parts[1], parts[2]
    if kind not in ("value", "identifier"):
        raise TemplateError(f"{source}: param {name!r} has unknown kind {kind!r}")
    default: str | None = None
    allowed: tuple[str, ...] = ()
    for opt in parts[3:]:
        if opt.startswith("default="):
            default = opt[len("default="):].strip()
        elif opt.startswith("allowed="):
            allowed = tuple(v.strip() for v in opt[len("allowed="):].split(",") if v.strip())
        elif opt:
            raise TemplateError(f"{source}: param {name!r} has unknown option {opt!r}")
    return ParamSpec(name=name, kind=kind, type=ptype, default=default, allowed=allowed)


def load_template(path: Path) -> Template:
    """Parse a single template `.sql` file."""
    text = path.read_text(encoding="utf-8")
    meta: dict[str, str] = {}
    params: list[ParamSpec] = []
    body_lines: list[str] = []
    in_header = True

    for line in text.splitlines():
        stripped = line.strip()
        if in_header and (stripped == "" or stripped.startswith("--")):
            content = stripped.lstrip("-").strip()
            if ":" in content:
                key, _, value = content.partition(":")
                key = key.strip().lower()
                if key == "param":
                    params.append(_parse_param_line(value.strip(), path.name))
                elif key in _METADATA_KEYS:
                    meta[key] = value.strip()
            continue
        in_header = False
        body_lines.append(line)

    body = "\n".join(body_lines).strip()
    if not body:
        raise TemplateError(f"{path.name}: no SQL body found")

    placeholders = set(PLACEHOLDER_RE.findall(body))
    declared = {p.name for p in params}
    if placeholders != declared:
        raise TemplateError(
            f"{path.name}: placeholders {sorted(placeholders)} do not match "
            f"declared params {sorted(declared)}"
        )

    keywords = tuple(
        k.strip().lower() for k in meta.get("keywords", "").split(",") if k.strip()
    )
    return Template(
        template_id=path.stem,
        title=meta.get("title", path.stem),
        target_database=meta.get("target_database", config.TARGET_DATABASE),
        carve_out=meta.get("carve_out", "none").lower(),
        keywords=keywords,
        params=tuple(params),
        sql_body=body,
        path=path,
    )


def load_all_templates() -> dict[str, Template]:
    """Load every `.sql` file in the templates directory, keyed by ID."""
    templates: dict[str, Template] = {}
    for path in sorted(config.TEMPLATES_DIR.glob("*.sql")):
        tmpl = load_template(path)
        templates[tmpl.template_id] = tmpl
    return templates


# --- Promotion register ----------------------------------------------------

def load_register() -> dict[str, RegisterEntry]:
    """Load the promotion register CSV, keyed by template ID."""
    entries: dict[str, RegisterEntry] = {}
    with config.REGISTRY_PATH.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            entry = RegisterEntry(
                template_id=row["template_id"].strip(),
                source_path=row["source_path"].strip(),
                status=row["status"].strip(),
                approver=row["approver"].strip(),
                approved_at=row["approved_at"].strip(),
                sme_role=row["sme_role"].strip(),
                sme_name=row["sme_name"].strip(),
                sme_signed_at=row["sme_signed_at"].strip(),
                benchmark_id=row["benchmark_id"].strip(),
                validator_passed=row["validator_passed"].strip(),
                freshness_caveat=row["freshness_caveat"].strip(),
                last_drift_check=row["last_drift_check"].strip(),
                notes=row["notes"].strip(),
            )
            if entry.status not in config.PROMOTION_STATUSES:
                raise TemplateError(
                    f"register: template {entry.template_id!r} has unknown "
                    f"status {entry.status!r}"
                )
            entries[entry.template_id] = entry
    return entries


def load_promoted_templates() -> dict[str, PromotedTemplate]:
    """Join templates to the register. Every template must be registered."""
    templates = load_all_templates()
    register = load_register()
    promoted: dict[str, PromotedTemplate] = {}
    for template_id, tmpl in templates.items():
        entry = register.get(template_id)
        if entry is None:
            raise TemplateError(
                f"template {template_id!r} is not in the promotion register"
            )
        promoted[template_id] = PromotedTemplate(template=tmpl, register=entry)
    return promoted


def get_promoted_template(template_id: str) -> PromotedTemplate | None:
    """Look up one promoted template by ID, or None if it does not exist."""
    return load_promoted_templates().get(template_id)
