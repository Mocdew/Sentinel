"""Measure ML flags the same way as rules alone (customer level, one window)."""
from __future__ import annotations

from collections import Counter

from ..baseline import AlertUnit, measure_units
from ..metrics import pr_curve
from .truth import Truth


def flag_units(flags) -> list[AlertUnit]:
    out = []
    for f in flags:
        d = f if isinstance(f, dict) else f.to_dict()
        from datetime import date
        day = d["date"] if not isinstance(d["date"], str) else date.fromisoformat(d["date"])
        out.append(AlertUnit(d["customer_id"], f"ml:{d['source']}", day))
    return out


def evaluate_flags(flags, truth: Truth, split: str, transactions: int, scores=None) -> dict:
    """Recall on the suspicious labels, flags on decoys by type, volume, and a PR curve.

    scores: optional {customer_id: best score in the window} for the precision-recall curve.
    """
    m, detail = measure_units(flag_units(flags), truth, split, transactions)
    lo, hi = truth.window(split)
    flagged = {u.customer_id for u in flag_units(flags) if lo <= u.day <= hi}
    decoys = {}
    for lb in truth.labels_where(truth="legitimate", split=split):
        row = decoys.setdefault(lb["typology"], {"customers": 0, "flagged": 0})
        cs = truth.customers_of(lb)
        row["customers"] += len(cs)
        row["flagged"] += len(cs & flagged)
    curve = []
    if scores:
        positives = truth.suspicious_customers(split)
        curve = [p.__dict__ for p in pr_curve(scores, positives)]
        step = max(1, len(curve) // 40)
        curve = curve[::step] + ([curve[-1]] if curve and curve[-1] is not curve[::step][-1] else [])
    return {"measure": m.to_dict(), **detail, "decoys_by_type": dict(sorted(decoys.items())), "pr_curve": curve,
            "flags_by_source": dict(Counter(u.source for u in flag_units(flags)))}


def render_eval(title: str, ev: dict, baseline: dict | None = None) -> str:
    m = ev["measure"]
    pct = lambda v: "-" if v is None else f"{100 * v:.1f}%"
    out = [f"# {title}", "", f"Window: {ev['window']['split']} ({ev['window']['from']} to {ev['window']['to']}). "
           "Unit: the customer. ML flags only; rule findings are measured separately.", "",
           "| Measure | ML flags | Rules alone |", "| --- | ---: | ---: |"]
    b = (baseline or {}).get("measure", {})
    out += [f"| Recall on suspicious customers | {pct(m['recall'])} ({ev['caught']} of {ev['suspicious_customers']}) | "
            f"{pct(b.get('recall'))} |",
            f"| Precision | {pct(m['precision'])} | {pct(b.get('precision'))} |",
            f"| Alerts per 1,000 transactions | {m['alerts_per_1000']:.2f} ({m['alerts']} flags) | "
            f"{b.get('alerts_per_1000', float('nan')):.2f} |",
            f"| ML-only patterns caught | {ev['ml_only_caught']} of {ev['ml_only_customers']} | "
            f"{(baseline or {}).get('ml_only_caught', '-')} of {(baseline or {}).get('ml_only_customers', '-')} |",
            "", "## By pattern", "", "| Pattern | Customers | Caught | Recall |", "| --- | ---: | ---: | ---: |"]
    for typ, v in ev["per_typology"].items():
        out.append(f"| {typ} | {v['customers']} | {v['caught']} | {pct(v['recall'])} |")
    out += ["", "## Decoys (legitimate look-alikes) flagged", "", "| Decoy | Customers | Flagged |", "| --- | ---: | ---: |"]
    for typ, v in ev["decoys_by_type"].items():
        out.append(f"| {typ} | {v['customers']} | {v['flagged']} |")
    if ev.get("pr_curve"):
        out += ["", "## Precision-recall curve (customer's best score in the window)", "",
                "| Threshold | Customers flagged | Recall | Precision |", "| ---: | ---: | ---: | ---: |"]
        for p in ev["pr_curve"]:
            out.append(f"| {p['threshold']:.3f} | {p['alerts']} | {pct(p['recall'])} | {pct(p['precision'])} |")
    return "\n".join(out) + "\n"
