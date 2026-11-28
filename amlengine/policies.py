"""Policy files: loading and validation.

Validation catches mistakes before a policy ever runs: unknown fields, typos in
enum values, wrong operators for a field's type, and profile settings that do
not exist. See docs/policy_format.md for the format.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import PROFILE_PREFIX, DataModel, Profile, read_yaml

KINDS = {"control", "detection"}
SEVERITIES = ("critical", "high", "medium", "low")
STATUSES = {"draft", "active", "retired"}
REQUIRED = ("id", "title", "kind", "fatf", "category", "severity", "owner", "status",
            "version", "description", "checks", "remediation", "review")
CHECK_REQUIRED = ("id", "applies_to", "description", "rule", "fail_message")
FATF_REF = re.compile(r"^R\.\d{1,2}$")
PLACEHOLDER = re.compile(r"{([^{}]+)}")

COMPARE_OPS = {"eq", "ne", "in", "not_in"}
ORDER_OPS = {"gt", "gte", "lt", "lte"}
DATE_OPS = {"before", "after", "on_or_before", "on_or_after"}
AGE_OPS = {"within_days", "within_months", "older_than_days"}
PRESENCE_OPS = {"exists", "missing"}
ALL_OPS = COMPARE_OPS | ORDER_OPS | DATE_OPS | AGE_OPS | PRESENCE_OPS
DATE_TYPES = {"date", "datetime"}
NUMBER_TYPES = {"integer", "number"}


@dataclass
class Check:
    id: str
    applies_to: str
    description: str
    rule: dict
    fail_message: str
    scope: dict | None = None


@dataclass
class Policy:
    id: str
    title: str
    kind: str
    fatf: list[str]
    category: str
    severity: str
    owner: str
    status: str
    version: int
    description: str
    checks: list[Check]
    remediation: str
    review: dict
    changelog: list = field(default_factory=list)
    path: Path | None = None


@dataclass
class Issue:
    where: str
    message: str

    def __str__(self) -> str:
        return f"{self.where}: {self.message}"


def policy_files(policies_dir: Path) -> list[Path]:
    return sorted(p for p in Path(policies_dir).rglob("*.yaml") if "drafts" not in p.parts)


def load_policy(path: Path) -> Policy:
    data = read_yaml(path) or {}
    missing = [k for k in REQUIRED if k not in data]
    if missing:
        raise ValueError(f"missing required keys: {', '.join(missing)}")
    checks = []
    for i, c in enumerate(data["checks"] or []):
        miss = [k for k in CHECK_REQUIRED if k not in c]
        if miss:
            raise ValueError(f"check #{i + 1} missing: {', '.join(miss)}")
        checks.append(Check(c["id"], c["applies_to"], c["description"], c["rule"], c["fail_message"], c.get("scope")))
    known = set(REQUIRED) | {"changelog"}
    extra = set(data) - known
    if extra:
        raise ValueError(f"unknown keys: {', '.join(sorted(extra))}")
    fields = {k: data[k] for k in REQUIRED if k != "checks"}
    return Policy(**fields, checks=checks, changelog=data.get("changelog") or [], path=Path(path))


def load_policies(policies_dir: Path) -> list[Policy]:
    return [load_policy(p) for p in policy_files(policies_dir)]


# ------------------------------------------------------------------ validation
class _Validator:
    def __init__(self, model: DataModel, profile: Profile):
        self.model = model
        self.profile = profile
        self.issues: list[Issue] = []

    def err(self, where: str, msg: str) -> None:
        self.issues.append(Issue(where, msg))

    def field_spec(self, entity: str, path: str, where: str):
        try:
            return self.model.resolve(entity, path)
        except KeyError as exc:
            self.err(where, f"field '{path}': {exc.args[0]}")
            return None

    def value(self, entity: str, value: Any, where: str) -> tuple[Any, str | None]:
        """Returns (resolved value or None, kind) where kind is literal|profile|field."""
        if isinstance(value, str) and value.startswith(PROFILE_PREFIX):
            try:
                return self.profile.lookup(value), "profile"
            except KeyError as exc:
                self.err(where, f"{value}: {exc.args[0]}")
                return None, None
        if isinstance(value, dict):
            if set(value) != {"field"}:
                self.err(where, "a value mapping must be exactly {field: <name>}")
                return None, None
            spec = self.field_spec(entity, value["field"], where)
            return spec, "field" if spec else None
        return value, "literal"

    def condition(self, entity: str, cond: Any, where: str) -> None:
        if not isinstance(cond, dict):
            self.err(where, "condition must be a mapping")
            return
        for combo in ("all", "any"):
            if combo in cond:
                if len(cond) != 1 or not isinstance(cond[combo], list) or not cond[combo]:
                    self.err(where, f"'{combo}' must be the only key and hold a non-empty list")
                    return
                for i, sub in enumerate(cond[combo]):
                    self.condition(entity, sub, f"{where}.{combo}[{i}]")
                return
        if "not" in cond:
            if len(cond) != 1:
                self.err(where, "'not' must be the only key")
                return
            self.condition(entity, cond["not"], f"{where}.not")
            return

        extra = set(cond) - {"field", "op", "value"}
        if extra or "field" not in cond or "op" not in cond:
            self.err(where, "a test needs 'field' and 'op' (and 'value'), nothing else")
            return
        op = cond["op"]
        if op not in ALL_OPS:
            self.err(where, f"unknown operator '{op}'")
            return
        spec = self.field_spec(entity, cond["field"], where)
        if op in PRESENCE_OPS:
            if "value" in cond:
                self.err(where, f"'{op}' takes no value")
            return
        if "value" not in cond:
            self.err(where, f"'{op}' needs a value")
            return
        resolved, kind = self.value(entity, cond["value"], where)
        if spec is None or kind is None:
            return

        ftype = spec.type
        if op in DATE_OPS:
            if ftype not in DATE_TYPES:
                self.err(where, f"'{op}' needs a date field; '{cond['field']}' is {ftype}")
            if kind == "field" and resolved.type not in DATE_TYPES:
                self.err(where, f"'{op}' must compare with a date field")
            if kind != "field":
                self.err(where, f"'{op}' must compare with another date field ({{field: ...}})")
        elif op in AGE_OPS:
            if ftype not in DATE_TYPES:
                self.err(where, f"'{op}' needs a date field; '{cond['field']}' is {ftype}")
            if kind == "field" or not isinstance(resolved, int) or isinstance(resolved, bool) or resolved < 0:
                self.err(where, f"'{op}' needs a whole number of days or months")
        elif op in ORDER_OPS:
            if ftype not in NUMBER_TYPES:
                self.err(where, f"'{op}' needs a number field; '{cond['field']}' is {ftype}")
            if kind != "field" and (isinstance(resolved, bool) or not isinstance(resolved, (int, float))):
                self.err(where, f"'{op}' needs a number, got {resolved!r}")
        elif op in COMPARE_OPS:
            if op in {"in", "not_in"} and kind != "field" and not isinstance(resolved, list):
                self.err(where, f"'{op}' needs a list of values")
            if kind == "literal" and ftype == "enum":
                values = resolved if isinstance(resolved, list) else [resolved]
                bad = [v for v in values if v not in spec.values]
                if bad:
                    self.err(where, f"{bad} not allowed for '{cond['field']}' (allowed: {spec.values})")
            if kind == "literal" and ftype == "boolean" and not isinstance(resolved, bool):
                self.err(where, f"'{cond['field']}' is true/false, got {resolved!r}")

    def policy(self, p: Policy) -> None:
        w = p.id
        if p.path and p.path.stem != p.id:
            self.err(w, f"file name {p.path.name} should match the policy id")
        if p.kind not in KINDS:
            self.err(w, f"kind must be one of {sorted(KINDS)}")
        if p.severity not in SEVERITIES:
            self.err(w, f"severity must be one of {list(SEVERITIES)}")
        if p.status not in STATUSES:
            self.err(w, f"status must be one of {sorted(STATUSES)}")
        if not isinstance(p.version, int) or p.version < 1:
            self.err(w, "version must be a whole number from 1")
        if not p.fatf or any(not FATF_REF.match(str(r)) for r in p.fatf):
            self.err(w, "fatf must list references like R.10")
        if not p.checks:
            self.err(w, "needs at least one check")
        if p.status == "active" and not (p.review or {}).get("reviewed_by"):
            self.err(w, "an active policy must record who reviewed it (review.reviewed_by)")
        seen = set()
        for c in p.checks:
            cw = f"{p.id}/{c.id}"
            if c.id in seen:
                self.err(cw, "duplicate check id")
            seen.add(c.id)
            if c.applies_to not in self.model.entities:
                self.err(cw, f"applies_to '{c.applies_to}' is not a table in the data model")
                continue
            if c.scope is not None:
                self.condition(c.applies_to, c.scope, f"{cw}.scope")
            self.condition(c.applies_to, c.rule, f"{cw}.rule")
            for ph in PLACEHOLDER.findall(c.fail_message):
                self.field_spec(c.applies_to, ph, f"{cw}.fail_message")


def validate_policies(policies_dir: Path, model: DataModel, profile: Profile) -> tuple[list[Policy], list[Issue]]:
    v = _Validator(model, profile)
    policies: list[Policy] = []
    ids: dict[str, Path] = {}
    for path in policy_files(policies_dir):
        try:
            p = load_policy(path)
        except Exception as exc:  # malformed file: report and keep going
            v.err(str(path.relative_to(policies_dir)), str(exc))
            continue
        if p.id in ids:
            v.err(p.id, f"duplicate policy id (also in {ids[p.id].name})")
        ids[p.id] = path
        v.policy(p)
        policies.append(p)
    return policies, v.issues
