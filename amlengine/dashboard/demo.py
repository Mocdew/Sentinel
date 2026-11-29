"""A small, self-contained world for Gate 5 and the dashboard tests.

A generated dataset (300 customers), one rules run, and a hand-made ranked queue:
three scenario items taken from real alerts (so decisions map back to them) and one
ML item. Everything lives in the folder given; nothing real is touched.
"""
from __future__ import annotations

import csv
import json
import shutil
from datetime import date
from pathlib import Path

from amlengine.config import DEFAULT_POLICIES, DEFAULT_PROFILE, DEFAULT_SCHEMA, DataModel, Profile
from amlengine.dashboard.settings import DEFAULT_DASHBOARD, Settings
from amlengine.generator import generate
from amlengine.runner import run_assessment

AS_OF = date(2026, 11, 28)


def build_world(tmp: Path, seed: int = 11) -> Settings:
    tmp = Path(tmp)
    data = tmp / "data"
    generate(data, Profile.load(), DataModel.load(), seed=seed, as_of=AS_OF, n_customers=300)
    profile = tmp / "profile.yaml"
    shutil.copy(DEFAULT_PROFILE, profile)
    run, paths = run_assessment(data_dir=data, policies_dir=DEFAULT_POLICIES, profile_path=profile,
                                schema_path=DEFAULT_SCHEMA, out_root=tmp / "reports", audit_path=tmp / "audit.jsonl",
                                include_drafts=True, run_id="run-test", actor="tester")
    run_dir = paths["results"].parent
    with (data / "alerts.csv").open(newline="") as fh:
        every = list(csv.DictReader(fh))
    alerts = [a for a in every if a["decision"] == "pending"][:2] + [a for a in every if a["decision"] != "pending"][:1]
    rows = [{"rank": i + 1, "customer_id": a["customer_id"], "source": f"scenario:{a['scenario']}",
             "day": a["created_date"], "probability": f"{0.9 - i * 0.1:.4f}", "above_cutoff": "True",
             "reasons": "An alert scenario fired (raises the likelihood) | Customer is high risk (raises the likelihood)"}
            for i, a in enumerate(alerts)]
    ml_cust = alerts[0]["customer_id"]
    rows.append({"rank": 4, "customer_id": ml_cust, "source": "ml:network", "day": "2026-11-20",
                 "probability": "0.2000", "above_cutoff": "False",
                 "reasons": "Part of a pattern found in the payment network (score 0.70) (raises the likelihood)"})
    with (run_dir / "ranked_queue.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, ["rank", "customer_id", "source", "day", "probability", "above_cutoff", "reasons"])
        w.writeheader()
        w.writerows(rows)
    (run_dir / "ml_flags.json").write_text(json.dumps({"summaries": {}, "flags": [{
        "flag_id": f"NET/{ml_cust}/2026-11-20", "source": "network", "entity": "customers", "record_id": ml_cust,
        "customer_id": ml_cust, "date": "2026-11-20", "score": 0.7, "threshold": 0.6, "model": "network-test",
        "reasons": ["Part of a 3-party circular flow"], "details": {}}]}))
    s = Settings.load(DEFAULT_DASHBOARD)
    s.database_url = f"sqlite:///{tmp / 'dash.db'}"
    s.users_file = tmp / "users.yaml"
    s.reports_dir = tmp / "reports"
    s.data_dir = data
    s.export_dir = tmp / "exports"
    s.audit_path = tmp / "audit.jsonl"
    s.profile_path = profile
    s.watch_state = tmp / "watch"
    s.extra = {"drafts_dir": tmp / "drafts", "models_dir": tmp / "models", "cards_dir": tmp / "cards",
               "test_mode": True, "session_minutes": 30}
    return s
