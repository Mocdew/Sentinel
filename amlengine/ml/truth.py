"""The right answers behind a synthetic dataset, at the customer level.

Labels point at accounts, transactions or customers; measurement works on
customers, so every label is mapped to the customers who own its records.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from ..config import Phase3Config
from ..dataset import read_table


@dataclass
class Truth:
    as_of: date
    cfg: Phase3Config
    labels: list[dict]
    owner: dict[str, str]                   # record id -> customer id
    alert_truth: dict[str, dict] = field(default_factory=dict)

    def customers_of(self, lb: dict) -> set[str]:
        return {self.owner[x] for x in lb["record_ids"].split(";") if x in self.owner}

    def window(self, split: str) -> tuple[date, date]:
        return self.cfg.window(split, self.as_of)

    def in_window(self, d: date, split: str | None) -> bool:
        if split is None:
            return True
        lo, hi = self.window(split)
        return lo <= d <= hi

    def labels_where(self, *, truth: str | None = None, typologies=None, split: str | None = None) -> list[dict]:
        out = []
        for lb in self.labels:
            if truth and lb["ground_truth"] != truth:
                continue
            if typologies is not None and lb["typology"] not in typologies:
                continue
            if split is not None and lb["split"] != split:
                continue
            out.append(lb)
        return out

    def suspicious_customers(self, split: str | None = None, typologies=None) -> set[str]:
        typologies = self.cfg.get("suspicious_typologies") if typologies is None else typologies
        return {c for lb in self.labels_where(truth="suspicious", typologies=typologies, split=split)
                for c in self.customers_of(lb)}

    def all_suspicious(self) -> set[str]:
        """Customers in any suspicious label, in any window: an alert on them is a true alert."""
        return self.suspicious_customers(None, self.cfg.get("suspicious_typologies"))

    def legitimate_customers(self, split: str | None = None) -> set[str]:
        return {c for lb in self.labels_where(truth="legitimate", split=split) for c in self.customers_of(lb)}

    def typology_of(self) -> dict[str, set[str]]:
        out: dict[str, set[str]] = {}
        for lb in self.labels:
            for c in self.customers_of(lb):
                out.setdefault(c, set()).add(lb["typology"])
        return out


def load_truth(data_dir: Path, cfg: Phase3Config | None = None, as_of: date | None = None) -> Truth:
    import json
    data_dir = Path(data_dir)
    cfg = cfg or Phase3Config.load()
    if as_of is None:
        as_of = date.fromisoformat(json.loads((data_dir / "manifest.json").read_text())["as_of"])
    owner: dict[str, str] = {}
    for c in read_table(data_dir / "customers.csv")[1]:
        owner[c["customer_id"]] = c["customer_id"]
    for a in read_table(data_dir / "accounts.csv")[1]:
        owner[a["account_id"]] = a["customer_id"]
    for t in read_table(data_dir / "transactions.csv")[1]:
        owner[t["transaction_id"]] = t["customer_id"]
    for name, key in (("alerts", "alert_id"), ("cases", "case_id")):
        for r in read_table(data_dir / f"{name}.csv")[1]:
            owner[r[key]] = r["customer_id"]
    labels = read_table(data_dir / "labels" / "planted_cases.csv")[1]
    at_path = data_dir / "labels" / "alert_truth.csv"
    alert_truth = {r["alert_id"]: r for r in read_table(at_path)[1]} if at_path.exists() else {}
    return Truth(as_of, cfg, labels, owner, alert_truth)
