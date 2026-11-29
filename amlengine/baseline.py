"""Rules alone: what the Phase 2 detection rules plus the bank's existing alert
scenarios catch, and at what alert volume. Phase 3 models must beat this.

An alert unit is (customer, source, day). Sources are a detection rule check
("TM-01/near-threshold-deposits") or an existing scenario ("scenario:large_cash").
"""
from __future__ import annotations

import getpass
import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from .audit import AuditLog
from .config import DataModel, Phase3Config, Profile
from .data import Dataset, file_sha256
from .engine import assess
from .features import compute_features
from .metrics import Measure, alerts_per_1000, precision, recall
from .ml.truth import Truth, load_truth
from .policies import validate_policies


@dataclass(frozen=True)
class AlertUnit:
    customer_id: str
    source: str
    day: date


def pass_through_fire_time(txs: list[dict], as_of: date, pt: dict) -> datetime | None:
    """When TM-02 would first fire: the outgoing payment that takes an inflow over the limit.

    Same definition as features.account_features (completed payments, inflows in the
    30 days before as_of, outflows strictly after the inflow and up to the window end).
    """
    end = datetime.combine(as_of, datetime.min.time())
    since = end - timedelta(days=30)
    done = sorted((t for t in txs if t["status"] == "completed"), key=lambda t: t["timestamp"])
    window = timedelta(hours=pt["window_hours"])
    best = None
    for inf in done:
        if inf["direction"] != "in" or not (since <= inf["timestamp"] < end) or inf["amount"] < pt["min_single_inflow"]:
            continue
        total = 0.0
        for t in done:
            if t["direction"] == "out" and inf["timestamp"] < t["timestamp"] <= inf["timestamp"] + window:
                total += t["amount"]
                if total / inf["amount"] >= pt["max_out_ratio"]:
                    best = t["timestamp"] if best is None else min(best, t["timestamp"])
                    break
    return best


def rule_alert_units(ds: Dataset, profile: Profile, policies, as_of: date, kinds: list[str]) -> list[AlertUnit]:
    chosen = [p for p in policies if p.kind in kinds]
    compute_features(ds, profile, as_of)
    _, findings = assess(chosen, ds, profile, as_of)
    txn = ds.index("transactions")
    acct = ds.index("accounts")
    by_acct = defaultdict(list)
    for t in ds.tables["transactions"]:
        if t["account_id"]:
            by_acct[t["account_id"]].append(t)
    pt = profile.lookup("$profile.pass_through")
    units = []
    for f in findings:
        if f.finding_type != "red_flag":
            continue
        source = f"{f.policy_id}/{f.check_id}"
        if f.entity == "transactions":
            t = txn[f.record_id]
            units.append(AlertUnit(t["customer_id"], source, t["timestamp"].date()))
        elif f.entity == "accounts":
            a = acct[f.record_id]
            when = pass_through_fire_time(by_acct[f.record_id], as_of, pt) if f.policy_id == "TM-02" else None
            units.append(AlertUnit(a["customer_id"], source, (when.date() if when else as_of - timedelta(days=1))))
        else:
            raise ValueError(f"no alert date rule for detection findings on {f.entity}")
    return units


def scenario_alert_units(ds: Dataset, truth: Truth) -> list[AlertUnit]:
    """Alerts from the bank's existing monitoring; control-test alerts are left out."""
    out = []
    for a in ds.tables["alerts"]:
        if truth.alert_truth.get(a["alert_id"], {}).get("control_test") == "true":
            continue
        out.append(AlertUnit(a["customer_id"], f"scenario:{a['scenario']}", a["created_date"]))
    return out


def measure_units(units, truth: Truth, split: str, transactions_in_window: int) -> tuple[Measure, dict]:
    """Recall, precision and volume for a set of alert units over one window."""
    lo, hi = truth.window(split)
    units = {u for u in units if lo <= u.day <= hi}
    alerted = {u.customer_id for u in units}
    positives = truth.suspicious_customers(split)
    true_any = truth.all_suspicious()
    ml_only = truth.suspicious_customers(split, truth.cfg.get("ml_only_typologies"))
    m = Measure(recall(alerted, positives), precision(sum(u.customer_id in true_any for u in units), len(units)),
                alerts_per_1000(len(units), transactions_in_window), len(units), transactions_in_window,
                recall(alerted, ml_only))
    per_typology = {}
    for typ in truth.cfg.get("suspicious_typologies"):
        pos = truth.suspicious_customers(split, [typ])
        per_typology[typ] = {"customers": len(pos), "caught": len(pos & alerted), "recall": recall(alerted, pos)}
    decoys = truth.legitimate_customers(split)
    detail = {
        "window": {"split": split, "from": lo.isoformat(), "to": hi.isoformat()},
        "suspicious_customers": len(positives), "caught": len(positives & alerted),
        "per_typology": per_typology,
        "per_source": dict(sorted(Counter(u.source for u in units).items())),
        "decoy_customers": len(decoys), "decoys_alerted": len(decoys & alerted),
        "ml_only_customers": len(ml_only), "ml_only_caught": len(ml_only & alerted),
        "ml_only_missed": sorted(ml_only - alerted),
        "missed": sorted(positives - alerted),
    }
    return m, detail


def transactions_in(ds: Dataset, truth: Truth, split: str) -> int:
    lo, hi = truth.window(split)
    return sum(1 for t in ds.tables["transactions"] if lo <= t["timestamp"].date() <= hi)


def compute_baseline(*, data_dir: Path, policies_dir: Path, profile_path: Path, schema_path: Path,
                     phase3_path: Path, split: str | None = None) -> dict:
    cfg = Phase3Config.load(phase3_path)
    model, profile = DataModel.load(schema_path), Profile.load(profile_path)
    policies, issues = validate_policies(policies_dir, model, profile)
    if issues:
        raise ValueError("policy files have problems; run `amlengine validate`")
    ds = Dataset.load(data_dir, model)
    truth = load_truth(data_dir, cfg)
    as_of = truth.as_of
    split = split or cfg.get("measurement.window")
    rules = cfg.get("measurement.rules_alone")
    units = rule_alert_units(ds, profile, policies, as_of, rules["rule_kinds"])
    if rules.get("include_scenario_alerts", True):
        units += scenario_alert_units(ds, truth)
    n_tx = transactions_in(ds, truth, split)
    m, detail = measure_units(units, truth, split, n_tx)
    used = sorted(p.id for p in policies if p.kind in rules["rule_kinds"])
    return {
        "kind": "rules_alone_baseline",
        "as_of": as_of.isoformat(),
        "measure": m.to_dict(),
        **detail,
        "rules": used,
        "includes_drafts": any(p.status != "active" for p in policies if p.id in used),
        "scenario_alerts": rules.get("include_scenario_alerts", True),
        "limits": ["TM-02 looks back 30 days from the as-of date, so rules alone can only be "
                   "measured on windows inside the last 30 days (validation and test)."],
        "hashes": {"data": ds.file_hashes, "phase3_config": file_sha256(phase3_path),
                   "policies": {p.id: file_sha256(p.path) for p in policies if p.id in used}},
    }


def write_baseline(result: dict, out: Path, audit: Path | None = None) -> Path:
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, default=str) + "\n")
    if audit:
        AuditLog(audit).record("baseline_computed", getpass.getuser(), {
            "file": str(out), "sha256": file_sha256(out), "window": result["window"],
            "measure": result["measure"], "data_file_hashes": result["hashes"]["data"]})
    return out


def load_baseline(path: Path, data_hashes: dict | None = None) -> dict:
    """Read a baseline file; refuse it if it was computed on different data."""
    result = json.loads(Path(path).read_text())
    if data_hashes is not None and result["hashes"]["data"] != data_hashes:
        raise ValueError(f"{path} was computed on different data; run `amlengine baseline` again")
    return result


def render_baseline(b: dict) -> str:
    m = b["measure"]
    pct = lambda v: "-" if v is None else f"{100 * v:.1f}%"
    lines = [f"Rules alone on the {b['window']['split']} window ({b['window']['from']} to {b['window']['to']})",
             f"  recall:            {pct(m['recall'])} ({b['caught']} of {b['suspicious_customers']} suspicious customers)",
             f"  precision:         {pct(m['precision'])}",
             f"  alerts per 1,000:  {m['alerts_per_1000']:.2f} ({m['alerts']} alerts, {m['transactions']:,} transactions)",
             f"  ML-only patterns:  {b['ml_only_caught']} of {b['ml_only_customers']} customers caught "
             f"({len(b['ml_only_missed'])} missed: the ML layer's target)",
             f"  decoys alerted:    {b['decoys_alerted']} of {b['decoy_customers']}", "  by pattern:"]
    for typ, v in b["per_typology"].items():
        lines.append(f"    {typ:24} {v['caught']:>3} of {v['customers']:>3}  {pct(v['recall'])}")
    return "\n".join(lines)
