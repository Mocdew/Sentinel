"""ML flags: their own output type, separate from rule findings.

A flag asks a person to look; it never sets or changes a policy's pass or fail.
Flags are written to ml_flags.json / ml_flags.csv in a run folder and get their
own section in report.md. results.json and findings.csv are never touched.
"""
from __future__ import annotations

import csv
import json
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

FLAG_COLUMNS = ["flag_id", "source", "entity", "record_id", "customer_id", "date", "score", "threshold",
                "model", "reasons"]
SECTION = "## ML flags (for review and ranking only)"
SOURCES = {"anomaly": "Unusual behaviour (anomaly detection)", "network": "Transaction network",
           "name_match": "Possible sanctions name match"}


@dataclass
class MLFlag:
    flag_id: str
    source: str          # anomaly | network | name_match
    entity: str          # customers | accounts | transactions
    record_id: str
    customer_id: str
    date: date
    score: float         # 0-1, higher = more suspicious
    threshold: float
    model: str           # model name and version that produced it
    reasons: list[str]
    details: dict = field(default_factory=dict)

    def __post_init__(self):
        if not self.reasons or not all(r.strip() for r in self.reasons):
            raise ValueError(f"flag {self.flag_id} has no plain-English reason")

    def to_dict(self) -> dict:
        d = asdict(self)
        d["date"] = self.date.isoformat()
        return d


def read_flags(run_dir: Path) -> list[dict]:
    p = Path(run_dir) / "ml_flags.json"
    return json.loads(p.read_text())["flags"] if p.exists() else []


def write_flags(run_dir: Path, source: str, flags: list[MLFlag], summary: dict | None = None) -> dict[str, Path]:
    """Replace this source's flags in the run folder, keeping other sources' flags."""
    run_dir = Path(run_dir)
    kept = [f for f in read_flags(run_dir) if f["source"] != source]
    every = kept + [f.to_dict() for f in flags]
    every.sort(key=lambda f: (f["source"], -f["score"], f["flag_id"]))
    meta_path = run_dir / "ml_flags.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    summaries = meta.get("summaries", {})
    if summary is not None:
        summaries[source] = summary
    meta_path.write_text(json.dumps({"note": "ML flags are for review and ranking; they never change a policy result.",
                                     "summaries": summaries, "flags": every}, indent=2, default=str) + "\n")
    with (run_dir / "ml_flags.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(FLAG_COLUMNS)
        for f in every:
            w.writerow([f["flag_id"], f["source"], f["entity"], f["record_id"], f["customer_id"], f["date"],
                        f"{f['score']:.4f}", f"{f['threshold']:.4f}", f["model"], " | ".join(f["reasons"])])
    set_report_section(run_dir, SECTION, render_flags(every, summaries))
    return {"flags_json": meta_path, "flags_csv": run_dir / "ml_flags.csv"}


def set_report_section(run_dir: Path, heading: str, body: str) -> None:
    """Replace one '## ' section of report.md (or add it at the end), leaving every other section alone."""
    report = Path(run_dir) / "report.md"
    if not report.exists():
        return
    lines = report.read_text().rstrip().split("\n")
    if heading in lines:
        start = lines.index(heading)
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
        lines = lines[:start] + lines[end:]
    text = "\n".join(lines).rstrip() + "\n\n" + body.rstrip() + "\n"
    report.write_text(text)


def render_flags(flags: list[dict], summaries: dict, per_source: int = 25) -> str:
    out = [SECTION, "",
           "These come from the phase 3 models. Each one asks an analyst to look at a customer; none of them "
           "changes a policy result above. Scores run from 0 to 1 (higher means more unusual).", ""]
    for source, title in SOURCES.items():
        mine = [f for f in flags if f["source"] == source]
        if not mine and source not in summaries:
            continue
        s = summaries.get(source, {})
        out += [f"### {title}", "", f"{len(mine)} flag(s)" + (f" · model `{s['model']}`" if s.get("model") else "")
                + (f" · threshold {s['threshold']:.3f}" if s.get("threshold") is not None else ""), ""]
        for f in mine[:per_source]:
            out.append(f"- **{f['customer_id']}** on {f['date']} · score {f['score']:.2f}")
            out += [f"    - {r}" for r in f["reasons"]]
        if len(mine) > per_source:
            out.append(f"- ... and {len(mine) - per_source} more in ml_flags.csv")
        out.append("")
    return "\n".join(out)
