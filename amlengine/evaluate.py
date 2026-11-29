"""Gate check: compare a run's findings with the planted labels.

Phase 2 gate: every planted breach caught, every finding explained. On synthetic
data we also require no unexpected findings, so the background stays clean.
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from .dataset import read_table


def evaluate_run(run_dir: Path, labels_path: Path) -> dict:
    results = json.loads((Path(run_dir) / "results.json").read_text())
    _, labels = read_table(labels_path)
    ran = {(s["policy_id"], s["check_id"]) for s in results["summaries"]}

    expected, ml_only, decoys = set(), [], []
    descriptions = {}
    rule_false_positive_keys = set()
    for lb in labels:
        if not lb["policy_id"]:
            (decoys if lb["expected_outcome"] == "clear" else ml_only).append(lb)
            continue
        if lb.get("ground_truth") == "legitimate":
            rule_false_positive_keys.update((lb["policy_id"], lb["check_id"], rid) for rid in lb["record_ids"].split(";"))
        for rid in lb["record_ids"].split(";"):
            key = (lb["policy_id"], lb["check_id"], rid, lb["expected_outcome"])
            expected.add(key)
            descriptions[key] = lb["description"]
    actual = {(f["policy_id"], f["check_id"], f["record_id"], f["outcome"]) for f in results["findings"]}

    not_run = sorted({(p, c) for p, c, _, _ in expected} - ran)
    expected = {k for k in expected if (k[0], k[1]) in ran}
    caught, missed, unexpected = expected & actual, expected - actual, actual - expected
    unexplained = [f["finding_id"] for f in results["findings"] if not f["message"] or not f["reasons"]]

    per_check = defaultdict(lambda: {"planted": 0, "caught": 0, "missed": 0, "unexpected": 0})
    for k in expected:
        per_check[k[:2]]["planted"] += 1
    for k in caught:
        per_check[k[:2]]["caught"] += 1
    for k in missed:
        per_check[k[:2]]["missed"] += 1
    for k in unexpected:
        per_check[k[:2]]["unexpected"] += 1

    flagged_records = defaultdict(set)
    for f in results["findings"]:
        flagged_records[f["entity"]].add(f["record_id"])
    def by_typology(group):
        rows: dict[str, dict] = {}
        for lb in group:
            ids = lb["record_ids"].split(";")
            row = rows.setdefault(lb["typology"], {"typology": lb["typology"], "cases": 0, "records": 0,
                                                   "cases_flagged_by_rules": 0, "example": lb["description"]})
            row["cases"] += 1
            row["records"] += len(ids)
            row["cases_flagged_by_rules"] += bool(set(ids) & flagged_records[lb["entity"]])
        return [rows[k] for k in sorted(rows)]

    ml_rows = by_typology(ml_only)
    decoy_rows = by_typology(decoys)
    rule_fp = sorted(k for k in caught if k[:3] in rule_false_positive_keys)

    return {
        "run_id": results["run_id"], "includes_drafts": results["includes_drafts"],
        "planted": len(expected), "caught": len(caught), "missed": sorted(missed), "unexpected": sorted(unexpected),
        "unexplained": unexplained, "not_run": not_run,
        "missed_descriptions": {"/".join(k[:3]): descriptions[k] for k in missed},
        "per_check": {f"{p}/{c}": v for (p, c), v in sorted(per_check.items())},
        "ml_only": ml_rows, "decoys": decoy_rows,
        "rule_false_positives": len(rule_fp), "rule_red_flags": sum(1 for f in results["findings"] if f["finding_type"] == "red_flag"),
        "gate_passed": not missed and not unexpected and not unexplained and not not_run,
    }


def render_evaluation(ev: dict) -> str:
    verdict = "PASSED" if ev["gate_passed"] else "NOT PASSED"
    out = [f"# Phase 2 gate check: {verdict}", "",
           f"Run `{ev['run_id']}` compared with the planted labels.", ""]
    if ev["includes_drafts"]:
        out += ["> The run used draft policies, so this proves the engine, not a signed-off compliance position.", ""]
    out += [
        f"- Planted breaches and data gaps caught: **{ev['caught']} of {ev['planted']}**",
        f"- Missed: **{len(ev['missed'])}**",
        f"- Unexpected findings (flagged but not planted): **{len(ev['unexpected'])}**",
        f"- Findings without a plain-English reason: **{len(ev['unexplained'])}**",
    ]
    if ev["not_run"]:
        out.append(f"- Labelled checks not run (policy not selected): {', '.join('/'.join(k) for k in ev['not_run'])}")
    out += ["", "| Check | Planted | Caught | Missed | Unexpected |", "| --- | ---: | ---: | ---: | ---: |"]
    for k, v in ev["per_check"].items():
        out.append(f"| {k} | {v['planted']} | {v['caught']} | {v['missed']} | {v['unexpected']} |")
    if ev["missed"]:
        out += ["", "## Missed", ""] + [f"- {'/'.join(k[:3])} ({k[3]}): {ev['missed_descriptions']['/'.join(k[:3])]}"
                                       for k in ev["missed"]]
    if ev["unexpected"]:
        out += ["", "## Unexpected", ""] + [f"- {'/'.join(k[:3])} ({k[3]})" for k in ev["unexpected"][:50]]
    out += ["", "## Patterns left for phase 3 (ML)", "",
            "No single rule is expected to catch these. A case counts as flagged if a rule flagged any of its records.", "",
            "| Pattern | Cases | Records | Cases flagged by rules | Example |", "| --- | ---: | ---: | ---: | --- |"]
    for r in ev["ml_only"]:
        out.append(f"| {r['typology']} | {r['cases']} | {r['records']} | {r['cases_flagged_by_rules']} | {r['example']} |")
    if ev["decoys"] or ev["rule_false_positives"]:
        out += ["", "## Decoys (legitimate look-alikes)", "",
                f"- Rule red flags on legitimate activity (planted, expected): **{ev['rule_false_positives']}** "
                f"of {ev['rule_red_flags']} red flags",
                "", "Decoys no rule should flag (any flag would also show above as unexpected):", "",
                "| Decoy | Cases | Cases flagged by rules | Example |", "| --- | ---: | ---: | --- |"]
        for r in ev["decoys"]:
            out.append(f"| {r['typology']} | {r['cases']} | {r['cases_flagged_by_rules']} | {r['example']} |")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- Gate 3
def gate3(run_dir: Path, phase3_path: Path | None = None) -> dict | None:
    """Rules alone against rules + ML on the test window, from a run made with `assess --ml`."""
    from .config import DEFAULT_PHASE3, Phase3Config
    from .metrics import Measure, gate_check
    p = Path(run_dir) / "ranking_eval.json"
    if not p.exists():
        return None
    ev = json.loads(p.read_text())
    cfg = Phase3Config.load(phase3_path or DEFAULT_PHASE3)
    cand, base = ev["results"]["test"], ev["baseline"]["test"]
    keys = ("recall", "precision", "alerts_per_1000", "alerts", "transactions", "ml_only_recall")
    c = Measure(**{k: cand["measure"].get(k) for k in keys})
    b = Measure(**{k: base["measure"].get(k) for k in keys})
    verdict = gate_check(c, b, cfg.get("gate"))
    models = ev.get("uses_models", {})
    unapproved = [k for k, v in models.items() if (v.get("approval") or {}).get("status") != "approved"]
    return {"verdict": verdict, "candidate": cand, "baseline": base, "targets": cfg.get("gate"), "models": models,
            "unapproved_models": unapproved, "includes_drafts": base.get("includes_drafts"), "ibm": ev.get("ibm"),
            "cutoff": ev.get("cutoff"), "test_average_precision": ev.get("test_average_precision")}


def render_gate3(g: dict) -> str:
    pct = lambda v: "-" if v is None else f"{100 * v:.1f}%"
    v, c, b, t = g["verdict"], g["candidate"], g["baseline"], g["targets"]
    cm, bm = c["measure"], b["measure"]
    out = [f"# Gate 3: {'PASSED' if v['passed'] else 'FAILED'}", "",
           "Fewer alerts than rules alone at the same catch rate, on the held-out test window "
           f"({c['window']['from']} to {c['window']['to']}). Unit: the customer.", ""]
    notes = []
    if g["unapproved_models"]:
        notes.append(f"models not approved ({', '.join(g['unapproved_models'])})")
    if g["includes_drafts"]:
        notes.append("draft policies")
    if notes:
        out += [f"> **Test run:** {' and '.join(notes)}. This proves the method on synthetic data; it is not a "
                "result to act on.", ""]
    out += ["| Test window | Rules alone | Rules + ML | Target | Result |", "| --- | ---: | ---: | --- | --- |",
            f"| Recall on suspicious customers | {pct(bm['recall'])} ({b['caught']} of {b['suspicious_customers']}) | "
            f"{pct(cm['recall'])} ({c['caught']} of {c['suspicious_customers']}) | at least rules alone | "
            f"{'pass' if v['checks']['recall']['passed'] else 'FAIL'} |",
            f"| Alerts per 1,000 transactions | {bm['alerts_per_1000']:.2f} | {cm['alerts_per_1000']:.2f} | "
            f"at most {v['checks']['alerts_per_1000']['target']:.2f} ({t['min_alert_reduction']:.0%} fewer) | "
            f"{'pass' if v['checks']['alerts_per_1000']['passed'] else 'FAIL'} |",
            f"| ML-only patterns rules miss, caught | 0 of {b['ml_only_missed']} (by definition) | "
            f"{c['rules_missed_caught']} of {c['rules_missed']} ({pct(cm['ml_only_recall'])}) | "
            f"at least {t['min_ml_only_recall']:.0%} | {'pass' if v['checks']['ml_only_recall']['passed'] else 'FAIL'} |",
            f"| Precision | {pct(bm['precision'])} | {pct(cm['precision'])} | (reported) | |",
            f"| Decoys wrongly alerted | {b['decoys_alerted']} of {b['decoy_customers']} | "
            f"{c['decoys_alerted']} of {c['decoy_customers']} | (reported) | |", "",
            f"Alert reduction: **{pct(v['alert_reduction'])}** ({bm['alerts']} alerts to {cm['alerts']}). "
            f"Queue cut-off {g['cutoff']:.3f}, chosen on the validation window. Ranking average precision on "
            f"analysts' test decisions: {g['test_average_precision']:.3f}.", ""]
    if not v["passed"]:
        out.append("**Why it fails:** " + "; ".join(
            f"{k} is {x['value'] if x['value'] is None else round(x['value'], 4)} against a target of {round(x['target'], 4)}"
            for k, x in v["checks"].items() if not x["passed"]) + ".")
        out.append("")
    out += ["Models: " + ", ".join(f"{k} {m['name']}" for k, m in g["models"].items()), ""]
    ibm = g.get("ibm") or {}
    if ibm.get("available"):
        out += ["## IBM benchmark (network detection only)", "",
                "| Measure | Value |", "| --- | ---: |",
                f"| Laundering accounts | {ibm['laundering_accounts']} |", f"| Flagged accounts | {ibm['flagged_accounts']} |",
                f"| Recall | {pct(ibm['recall'])} |", f"| Precision | {pct(ibm['precision'])} |", ""]
    else:
        out += [f"IBM benchmark: {ibm.get('note', 'not run')}.", ""]
    return "\n".join(out)
