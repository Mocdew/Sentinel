"""Load a dataset into typed records the engine can evaluate."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from .config import DataModel, FieldSpec
from .dataset import read_table, validate_dataset


def _convert(spec: FieldSpec, raw: str) -> Any:
    if raw == "":
        return None
    t = spec.type
    if t == "date":
        return date.fromisoformat(raw)
    if t == "datetime":
        return datetime.fromisoformat(raw)
    if t == "number":
        return float(raw)
    if t == "integer":
        return int(raw)
    if t == "boolean":
        return raw == "true"
    if t == "list":
        return [x for x in raw.split(";") if x]
    return raw


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


@dataclass
class Dataset:
    model: DataModel
    path: Path
    tables: dict[str, list[dict]]
    manifest: dict = field(default_factory=dict)
    file_hashes: dict[str, str] = field(default_factory=dict)
    _index: dict[str, dict[str, dict]] = field(default_factory=dict, repr=False)

    @classmethod
    def load(cls, path: Path, model: DataModel) -> "Dataset":
        path = Path(path)
        _, problems = validate_dataset(path, model)
        if problems:
            raise ValueError("dataset does not match the data model:\n  " + "\n  ".join(problems[:10]))
        tables, hashes = {}, {}
        for name, ent in model.entities.items():
            f = path / f"{name}.csv"
            _, rows = read_table(f)
            specs = {k: s for k, s in ent.fields.items() if not s.derived}
            tables[name] = [{k: _convert(specs[k], v) for k, v in row.items()} for row in rows]
            hashes[f.name] = file_sha256(f)
        manifest_path = path / "manifest.json"
        manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
        return cls(model, path, tables, manifest, hashes)

    def index(self, entity: str) -> dict[str, dict]:
        if entity not in self._index:
            key = self.model.entities[entity].key
            self._index[entity] = {r[key]: r for r in self.tables[entity]}
        return self._index[entity]

    def get(self, entity: str, record: dict, path: str) -> Any:
        """Value of 'field' or 'relation.field' (chains allowed); None when absent."""
        ent = self.model.entities[entity]
        cur = record
        *rels, last = path.split(".")
        for rel in rels:
            r = ent.relations[rel]
            key = cur.get(r["via"])
            if key is None:
                return None
            cur = self.index(r["entity"]).get(key)
            if cur is None:
                return None
            ent = self.model.entities[r["entity"]]
        return cur.get(last)

    def record_id(self, entity: str, record: dict) -> str:
        return str(record[self.model.entities[entity].key])
