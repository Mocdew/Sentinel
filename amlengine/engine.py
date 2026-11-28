"""The rule engine: runs policy checks over a dataset and explains every result.

Results per record: pass, fail, insufficient_evidence (a needed value is empty)
or not_applicable (outside the check's scope). Combination rules are the ones
written in docs/policy_format.md.
"""
from __future__ import annotations

import calendar
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from typing import Any

from .config import PROFILE_PREFIX, Profile
from .data import Dataset
from .policies import Check, Policy

PASS, FAIL, MISSING, NA = "pass", "fail", "insufficient_evidence", "not_applicable"
PLACEHOLDER = re.compile(r"{([^{}]+)}")
NOUN = {"customers": "Customer", "accounts": "Account", "transactions": "Transaction", "alerts": "Alert",
        "cases": "Case", "record_stores": "Record store", "sanctions_entries": "Sanctions entry"}
ACRONYMS = {"id": "ID", "edd": "EDD", "kyc": "KYC", "pep": "PEP", "7d": "(7 days)", "24h": "(24 hours)",
            "30d": "(30 days)", "48h": "(48 hours)"}
MUST = {"eq": "be", "ne": "not be", "gt": "be more than", "gte": "be at least", "lt": "be less than",
        "lte": "be at most", "in": "be one of", "not_in": "not be one of", "before": "be before",
        "after": "be after", "on_or_before": "be on or before", "on_or_after": "be on or after",
        "within_days": "be within the last", "within_months": "be within the last",
        "older_than_days": "be more than"}


# ------------------------------------------------------------------ wording
def human(path: str) -> str:
    """'customer.id_verified_date' -> "customer's ID verified date"."""
    parts = []
    for i, seg in enumerate(path.split(".")):
        words = " ".join(ACRONYMS.get(w, w) for w in seg.split("_"))
        parts.append(words + ("'s" if i < path.count(".") else ""))
    return " ".join(parts)


def fmt(v: Any) -> str:
    if v is None:
        return "not recorded"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float):
        return f"{v:,.2f}"
    if isinstance(v, int):
        return f"{v:,}"
    if isinstance(v, list):
        return ", ".join(fmt(x) for x in v) if v else "none"
    return str(v)


def jsonable(v: Any) -> Any:
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if isinstance(v, list):
        return [jsonable(x) for x in v]
    return v


def months_before(day: date, months: int) -> date:
    y, m = divmod(day.month - 1 - months, 12)
    year, month = day.year + y, m + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def as_date(v: Any) -> date:
    return v.date() if isinstance(v, datetime) else v


# ------------------------------------------------------------------ evaluation
@dataclass
class Eval:
    status: str
    reasons: list[str] = field(default_factory=list)
    partial: int = 0  # passing parts inside a failed 'all' (used to pick the relevant branch of an 'any')


class Evaluator:
    def __init__(self, ds: Dataset, profile: Profile, as_of: date):
        self.ds, self.profile, self.as_of = ds, profile, as_of

    def _value(self, entity: str, rec: dict, value: Any) -> tuple[Any, str]:
        if isinstance(value, str) and value.startswith(PROFILE_PREFIX):
            v = self.profile.lookup(value)
            return v, f"{fmt(v)} (country profile: {value[len(PROFILE_PREFIX):]})"
        if isinstance(value, dict):
            v = self.ds.get(entity, rec, value["field"])
            return v, f"the {human(value['field'])} ({fmt(v)})"
        return value, fmt(value)

    def evaluate(self, entity: str, cond: dict, rec: dict) -> Eval:
        if "all" in cond:
            parts = [self.evaluate(entity, c, rec) for c in cond["all"]]
            fails = [p for p in parts if p.status == FAIL]
            if fails:
                return Eval(FAIL, [r for p in fails for r in p.reasons], sum(p.status == PASS for p in parts))
            missing = [p for p in parts if p.status == MISSING]
            if missing:
                return Eval(MISSING, [r for p in missing for r in p.reasons])
            return Eval(PASS)
        if "any" in cond:
            parts = [self.evaluate(entity, c, rec) for c in cond["any"]]
            if any(p.status == PASS for p in parts):
                return Eval(PASS)
            missing = [p for p in parts if p.status == MISSING]
            if missing:
                return Eval(MISSING, list(dict.fromkeys(r for p in missing for r in p.reasons)))
            relevant = [p for p in parts if p.partial > 0] or parts  # the branch that half-matched explains best
            reasons = [" and ".join(p.reasons) for p in relevant]
            if len(reasons) > 1:
                return Eval(FAIL, ["none of the allowed cases applies: " + " / ".join(reasons)])
            return Eval(FAIL, reasons)
        if "not" in cond:
            inner = self.evaluate(entity, cond["not"], rec)
            if inner.status == MISSING:
                return inner
            if inner.status == PASS:
                return Eval(FAIL, [f"this must not be the case: {self.describe(cond['not'])}"])
            return Eval(PASS)
        return self._leaf(entity, cond, rec)

    def _leaf(self, entity: str, cond: dict, rec: dict) -> Eval:
        f, op = cond["field"], cond["op"]
        actual = self.ds.get(entity, rec, f)
        if op == "exists":
            return Eval(PASS) if actual is not None else Eval(FAIL, [f"{human(f)} is not recorded"])
        if op == "missing":
            return Eval(PASS) if actual is None else Eval(FAIL, [f"{human(f)} should be empty but is {fmt(actual)}"])
        if actual is None:
            return Eval(MISSING, [f"{human(f)} is not recorded, so this can't be checked"])
        expected, label = self._value(entity, rec, cond["value"])
        if expected is None and isinstance(cond["value"], dict):
            return Eval(MISSING, [f"{human(cond['value']['field'])} is not recorded, so this can't be checked"])

        shown = fmt(actual)
        if op in ("within_days", "within_months", "older_than_days"):
            age = (self.as_of - as_date(actual)).days
            if op == "within_days":
                ok = age <= expected
            elif op == "older_than_days":
                ok = age > expected
            else:
                ok = as_date(actual) >= months_before(self.as_of, expected)
            unit = "months" if op == "within_months" else "days"
            label = label.replace(fmt(expected), f"{fmt(expected)} {unit}", 1) + (" ago" if op == "older_than_days" else "")
            shown = f"{fmt(actual)} ({age:,} days ago)"
        elif op in ("before", "after", "on_or_before", "on_or_after"):
            a, e = as_date(actual), as_date(expected)
            ok = {"before": a < e, "after": a > e, "on_or_before": a <= e, "on_or_after": a >= e}[op]
        else:
            ok = {"eq": lambda: actual == expected, "ne": lambda: actual != expected,
                  "gt": lambda: actual > expected, "gte": lambda: actual >= expected,
                  "lt": lambda: actual < expected, "lte": lambda: actual <= expected,
                  "in": lambda: actual in expected, "not_in": lambda: actual not in expected}[op]()
        if ok:
            return Eval(PASS)
        return Eval(FAIL, [f"{human(f)} is {shown}, but it must {MUST[op]} {label}"])

    def describe(self, cond: dict) -> str:
        if "all" in cond:
            return " and ".join(self.describe(c) for c in cond["all"])
        if "any" in cond:
            return " or ".join(self.describe(c) for c in cond["any"])
        if "not" in cond:
            return f"not ({self.describe(cond['not'])})"
        if cond["op"] in ("exists", "missing"):
            return f"{human(cond['field'])} is {'recorded' if cond['op'] == 'exists' else 'empty'}"
        value = cond["value"]
        if isinstance(value, str) and value.startswith(PROFILE_PREFIX):
            value = self.profile.lookup(value)
        elif isinstance(value, dict):
            value = human(value["field"])
        return f"{human(cond['field'])} {MUST[cond['op']].replace('be ', 'is ', 1)} {fmt(value)}"


# ------------------------------------------------------------------ running checks
@dataclass
class Finding:
    finding_id: str
    policy_id: str
    policy_version: int
    policy_status: str
    check_id: str
    kind: str            # control | detection
    finding_type: str    # breach | red_flag | insufficient_evidence
    outcome: str         # fail | insufficient_evidence
    severity: str
    category: str
    fatf: list[str]
    owner: str
    entity: str
    record_id: str
    message: str
    reasons: list[str]
    remediation: str
    evidence: dict

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class CheckSummary:
    policy_id: str
    check_id: str
    entity: str
    kind: str
    severity: str
    records: int = 0
    passed: int = 0
    failed: int = 0
    insufficient: int = 0
    not_applicable: int = 0

    @property
    def applicable(self) -> int:
        return self.passed + self.failed + self.insufficient

    def to_dict(self) -> dict:
        return {**asdict(self), "applicable": self.applicable}


def _fields(cond: dict | None) -> list[str]:
    if not cond:
        return []
    for k in ("all", "any"):
        if k in cond:
            return [f for c in cond[k] for f in _fields(c)]
    if "not" in cond:
        return _fields(cond["not"])
    out = [cond["field"]]
    if isinstance(cond.get("value"), dict):
        out.append(cond["value"]["field"])
    return out


def run_check(ev: Evaluator, policy: Policy, check: Check) -> tuple[CheckSummary, list[Finding]]:
    ds, entity = ev.ds, check.applies_to
    summary = CheckSummary(policy.id, check.id, entity, policy.kind, policy.severity)
    evidence_fields = list(dict.fromkeys(_fields(check.scope) + _fields(check.rule) + PLACEHOLDER.findall(check.fail_message)))
    findings: list[Finding] = []
    for rec in ds.tables[entity]:
        summary.records += 1
        if check.scope is not None and ev.evaluate(entity, check.scope, rec).status != PASS:
            summary.not_applicable += 1  # empty scope fields mean the record is out of scope
            continue
        result = ev.evaluate(entity, check.rule, rec)
        if result.status == PASS:
            summary.passed += 1
            continue
        rid = ds.record_id(entity, rec)
        if result.status == FAIL:
            summary.failed += 1
            message = PLACEHOLDER.sub(lambda m: fmt(ds.get(entity, rec, m.group(1))), check.fail_message)
            ftype = "red_flag" if policy.kind == "detection" else "breach"
        else:
            summary.insufficient += 1
            message = f"{NOUN.get(entity, entity)} {rid} could not be checked against {policy.id}: missing data"
            ftype = "insufficient_evidence"
        evidence = {ds.model.entities[entity].key: rid}
        evidence.update({f: jsonable(ds.get(entity, rec, f)) for f in evidence_fields})
        findings.append(Finding(
            f"{policy.id}/{check.id}/{rid}", policy.id, policy.version, policy.status, check.id, policy.kind,
            ftype, result.status, policy.severity, policy.category, list(policy.fatf), policy.owner, entity, rid,
            message, result.reasons, policy.remediation.strip(), evidence))
    return summary, findings


def assess(policies: list[Policy], ds: Dataset, profile: Profile, as_of: date) -> tuple[list[CheckSummary], list[Finding]]:
    ev = Evaluator(ds, profile, as_of)
    summaries, findings = [], []
    for p in sorted(policies, key=lambda p: p.id):
        for c in p.checks:
            s, f = run_check(ev, p, c)
            summaries.append(s)
            findings.extend(f)
    return summaries, findings
