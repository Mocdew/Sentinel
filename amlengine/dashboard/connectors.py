"""Evidence connectors: where the dashboard gets customer records from.

The screens ask a connector for a customer's profile, accounts and transactions,
and which customer a record belongs to. `FileExportConnector` reads the CSV exports
the engine already uses. A bank adds a connector for its own systems (core banking,
KYC, screening, case management) with the same four methods, and names it in
config/dashboard.yaml; nothing else changes.
"""
from __future__ import annotations

from pathlib import Path
from typing import Protocol

from ..config import DataModel
from ..data import Dataset


class EvidenceConnector(Protocol):
    name: str

    def customer(self, customer_id: str) -> dict | None: ...
    def accounts(self, customer_id: str) -> list[dict]: ...
    def transactions(self, customer_id: str, limit: int = 200) -> list[dict]: ...
    def customer_of(self, entity: str, record_id: str) -> str | None: ...
    def file_hashes(self) -> dict: ...


class FileExportConnector:
    name = "file_export"

    def __init__(self, data_dir: Path, schema_path: Path):
        self.data_dir = Path(data_dir)
        self._ds = None
        self._schema = schema_path

    @property
    def ds(self) -> Dataset:
        if self._ds is None:
            self._ds = Dataset.load(self.data_dir, DataModel.load(self._schema))
            self._by_customer = {}
            for name in ("accounts", "transactions", "alerts", "cases"):
                for r in self._ds.tables[name]:
                    self._by_customer.setdefault((name, r.get("customer_id")), []).append(r)
        return self._ds

    def file_hashes(self) -> dict:
        return self.ds.file_hashes

    def available(self) -> bool:
        return (self.data_dir / "customers.csv").exists()

    def customer(self, customer_id: str) -> dict | None:
        return self.ds.index("customers").get(customer_id)

    def accounts(self, customer_id: str) -> list[dict]:
        self.ds
        return list(self._by_customer.get(("accounts", customer_id), []))

    def transactions(self, customer_id: str, limit: int = 200) -> list[dict]:
        self.ds
        rows = sorted(self._by_customer.get(("transactions", customer_id), []), key=lambda t: t["timestamp"], reverse=True)
        return rows[:limit]

    def alerts(self, customer_id: str) -> list[dict]:
        self.ds
        return list(self._by_customer.get(("alerts", customer_id), []))

    def customer_of(self, entity: str, record_id: str) -> str | None:
        if entity == "customers":
            return record_id
        rec = self.ds.index(entity).get(record_id) if entity in self.ds.tables else None
        return (rec or {}).get("customer_id") or None


CONNECTORS = {"file_export": FileExportConnector}


def make(name: str, data_dir: Path, schema_path: Path):
    if name not in CONNECTORS:
        raise ValueError(f"unknown evidence connector '{name}'; known: {', '.join(CONNECTORS)}")
    return CONNECTORS[name](data_dir, schema_path)
