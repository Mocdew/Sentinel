"""The dashboard database: a read model of the run folders, plus the dashboard's own action log.

Run folders stay the record of what the engine found; `load_runs` copies them in
(each run once, by run_id) so the screens can query across runs. What people do on
the dashboard goes into `actions`, and also into the hash-chained audit log.

SQLAlchemy Core, so the same code runs on SQLite (demo, tests) and PostgreSQL.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from sqlalchemy import (JSON, Boolean, Column, Float, Integer, MetaData, String, Table, Text, create_engine, func,
                        insert, select)

meta = MetaData()

runs = Table("runs", meta,
             Column("run_id", String(64), primary_key=True),
             Column("generated_at", String(32)), Column("as_of", String(10)),
             Column("includes_drafts", Boolean), Column("profile_version", Integer),
             Column("profile_sha256", String(64)), Column("has_ml", Boolean), Column("has_queue", Boolean),
             Column("data_current", Boolean),  # the run used the dataset the connector reads now
             Column("path", Text), Column("totals", JSON), Column("policies", JSON))

checks = Table("check_results", meta,
               Column("id", Integer, primary_key=True, autoincrement=True),
               Column("run_id", String(64), index=True), Column("policy_id", String(16)),
               Column("check_id", String(80)), Column("entity", String(32)), Column("kind", String(16)),
               Column("severity", String(16)), Column("fatf", JSON), Column("applicable", Integer),
               Column("passed", Integer), Column("failed", Integer), Column("insufficient", Integer))

findings = Table("findings", meta,
                 Column("id", Integer, primary_key=True, autoincrement=True),
                 Column("run_id", String(64), index=True), Column("finding_id", String(160)),
                 Column("policy_id", String(16)), Column("check_id", String(80)), Column("kind", String(16)),
                 Column("finding_type", String(32)), Column("severity", String(16)), Column("fatf", JSON),
                 Column("entity", String(32)), Column("record_id", String(64)),
                 Column("customer_id", String(32), index=True), Column("message", Text),
                 Column("reasons", JSON), Column("remediation", Text))

flags = Table("ml_flags", meta,
              Column("id", Integer, primary_key=True, autoincrement=True),
              Column("run_id", String(64), index=True), Column("flag_id", String(120)),
              Column("source", String(32)), Column("customer_id", String(32), index=True),
              Column("date", String(10)), Column("score", Float), Column("model", String(64)),
              Column("reasons", JSON), Column("details", JSON))

queue = Table("queue", meta,
              Column("id", Integer, primary_key=True, autoincrement=True),
              Column("run_id", String(64), index=True), Column("rank", Integer),
              Column("item_id", String(120), index=True), Column("customer_id", String(32), index=True),
              Column("source", String(64)), Column("day", String(10)), Column("probability", Float),
              Column("above_cutoff", Boolean), Column("reasons", JSON))

actions = Table("actions", meta,
                Column("id", Integer, primary_key=True, autoincrement=True),
                Column("ts", String(32)), Column("actor", String(80)), Column("role", String(32)),
                Column("action", String(32)), Column("item_id", String(160)), Column("customer_id", String(32)),
                Column("note", Text), Column("details", JSON))


def item_id(customer_id: str, source: str, day: str) -> str:
    return f"{customer_id}|{source}|{day}"


def connect(url: str):
    if url.startswith("sqlite:///") and url != "sqlite:///:memory:":
        Path(url[len("sqlite:///"):]).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(url, future=True)
    meta.create_all(engine)
    return engine


def _reasons(text: str) -> list[str]:
    return [r.strip() for r in (text or "").split(" | ") if r.strip()]


def load_run(engine, run_dir: Path, connector=None) -> bool:
    """Copy one run folder in. False if it was already loaded (runs never change once written).

    Findings are linked to customers through the connector only when the run used the
    same data files the connector reads now (same hashes); an older run's record IDs
    may point at different people in a regenerated dataset, so they stay unlinked.
    """
    run_dir = Path(run_dir)
    res_path = run_dir / "results.json"
    if not res_path.exists():
        return False
    r = json.loads(res_path.read_text())
    with engine.begin() as cx:
        if cx.execute(select(runs.c.run_id).where(runs.c.run_id == r["run_id"])).first():
            return False
        has_queue = (run_dir / "ranked_queue.csv").exists()
        current = bool(connector) and connector.file_hashes() == r["data"].get("file_hashes")
        customer_of = connector.customer_of if current else None
        cx.execute(insert(runs), [{
            "run_id": r["run_id"], "generated_at": r["generated_at"], "as_of": r["as_of"],
            "includes_drafts": r["includes_drafts"], "profile_version": r["profile"].get("version", 1),
            "profile_sha256": r["profile"]["sha256"], "has_ml": (run_dir / "ml_flags.json").exists(),
            "has_queue": has_queue, "data_current": current, "path": str(run_dir), "totals": r["totals"], "policies": r["policies"]}])
        fatf = {p["id"]: p.get("fatf") for p in r["policies"]}
        by_check = {(f["policy_id"], f["check_id"]): f["fatf"] for f in r["findings"]}
        if r["summaries"]:
            cx.execute(insert(checks), [{
                "run_id": r["run_id"], "policy_id": s["policy_id"], "check_id": s["check_id"], "entity": s["entity"],
                "kind": s["kind"], "severity": s["severity"],
                "fatf": by_check.get((s["policy_id"], s["check_id"])) or fatf.get(s["policy_id"]),
                "applicable": s["applicable"], "passed": s["passed"], "failed": s["failed"],
                "insufficient": s["insufficient"]} for s in r["summaries"]])
        if r["findings"]:
            cx.execute(insert(findings), [{
                "run_id": r["run_id"], "finding_id": f["finding_id"], "policy_id": f["policy_id"],
                "check_id": f["check_id"], "kind": f["kind"], "finding_type": f["finding_type"],
                "severity": f["severity"], "fatf": f["fatf"], "entity": f["entity"], "record_id": f["record_id"],
                "customer_id": customer_of(f["entity"], f["record_id"]) if customer_of else None,
                "message": f["message"], "reasons": f["reasons"], "remediation": f["remediation"]}
                for f in r["findings"]])
        fl_path = run_dir / "ml_flags.json"
        if fl_path.exists():
            fl = json.loads(fl_path.read_text()).get("flags", [])
            if fl:
                cx.execute(insert(flags), [{
                    "run_id": r["run_id"], "flag_id": f["flag_id"], "source": f["source"],
                    "customer_id": f.get("customer_id"), "date": str(f["date"])[:10], "score": f["score"],
                    "model": f.get("model"), "reasons": f.get("reasons") or [], "details": f.get("details") or {}}
                    for f in fl])
        if has_queue:
            with (run_dir / "ranked_queue.csv").open(newline="") as fh:
                rows = list(csv.DictReader(fh))
            if rows:
                cx.execute(insert(queue), [{
                    "run_id": r["run_id"], "rank": int(q["rank"]),
                    "item_id": item_id(q["customer_id"], q["source"], q["day"]), "customer_id": q["customer_id"],
                    "source": q["source"], "day": q["day"], "probability": float(q["probability"]),
                    "above_cutoff": q["above_cutoff"] == "True", "reasons": _reasons(q["reasons"])} for q in rows])
    return True


def load_runs(engine, reports_dir: Path, connector=None) -> list[str]:
    loaded = []
    for d in sorted(Path(reports_dir).glob("run-*")):
        if load_run(engine, d, connector):
            loaded.append(d.name)
    return loaded


def counts(engine) -> dict:
    with engine.connect() as cx:
        return {t.name: cx.execute(select(func.count()).select_from(t)).scalar_one()
                for t in (runs, checks, findings, flags, queue, actions)}


# Web sign-ins (amlengine/api). Only a hash of the cookie's token is kept, so a copy of the
# database cannot be used to take over a session.
sessions = Table("sessions", meta,
                 Column("token_sha256", String(64), primary_key=True),
                 Column("user", String(80)), Column("role", String(32)),
                 Column("created", String(32)), Column("last_seen", String(32)))
