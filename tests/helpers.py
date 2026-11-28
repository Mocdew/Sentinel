"""Build tiny datasets by hand: only the fields a test cares about, the rest filled with valid defaults."""
import csv
import json
from datetime import date, datetime
from pathlib import Path

from amlengine.config import DataModel
from amlengine.dataset import ALERT_TRUTH_COLUMNS, LABEL_COLUMNS

AS_OF = date(2026, 11, 28)
DEFAULTS = {
    "customers": {"customer_type": "individual", "relationship_type": "account_holder", "country": "XX",
                  "onboarded_date": "2024-01-01", "status": "active", "id_verified_date": "2024-01-01",
                  "risk_rating": "low", "risk_rated_date": "2024-01-01", "is_pep": "false",
                  "last_kyc_review_date": "2026-06-01", "last_sanctions_screen_date": "2026-11-20"},
    "accounts": {"product": "current", "opened_date": "2024-01-02", "status": "active"},
    "transactions": {"currency": "USD", "channel": "online", "cross_border": "false",
                     "screening_status": "not_applicable", "status": "completed"},
    "alerts": {"scenario": "rapid_movement", "decision": "not_suspicious"},
    "cases": {}, "sanctions_entries": {"list_name": "TEST", "entity_type": "individual", "listed_date": "2020-01-01"},
    "record_stores": {"retention_years": "10", "deletion_mode": "manual", "record_types": "transactions"},
}
IN = {"transfer_in", "cash_deposit", "wire_in"}


def tx(tid, cust, acct, when, ttype, amount, **kw):
    """One transaction row; `when` is 'YYYY-MM-DD HH:MM'."""
    return {"transaction_id": tid, "timestamp": datetime.fromisoformat(when).isoformat(timespec="seconds"),
            "customer_id": cust, "account_id": acct or "", "type": ttype, "direction": "in" if ttype in IN else "out",
            "amount": f"{amount:.2f}", **kw}


def label(lid, typology, entity, records, event, *, truth="suspicious", outcome="detect", policy="", check="",
          split=""):
    return {"label_id": lid, "typology": typology, "policy_id": policy, "check_id": check, "entity": entity,
            "expected_outcome": outcome, "record_ids": ";".join(records), "related_ids": ";".join(records),
            "description": typology, "ground_truth": truth, "event_date": event, "split": split}


def write_dataset(path: Path, tables: dict, labels=(), alert_truth=(), as_of: date = AS_OF) -> Path:
    path = Path(path)
    (path / "labels").mkdir(parents=True, exist_ok=True)
    model = DataModel.load()
    for name, ent in model.entities.items():
        cols = [f for f, s in ent.fields.items() if not s.derived]
        with (path / f"{name}.csv").open("w", newline="") as fh:
            w = csv.DictWriter(fh, cols)
            w.writeheader()
            for row in tables.get(name, []):
                w.writerow({c: row.get(c, DEFAULTS[name].get(c, "")) for c in cols})
    with (path / "labels" / "planted_cases.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, LABEL_COLUMNS)
        w.writeheader()
        w.writerows(labels)
    with (path / "labels" / "alert_truth.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, ALERT_TRUTH_COLUMNS)
        w.writeheader()
        w.writerows(alert_truth)
    (path / "manifest.json").write_text(json.dumps({"as_of": as_of.isoformat()}))
    return path
