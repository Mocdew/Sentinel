"""Loading the country profile and the data model."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PROFILE = ROOT / "profiles" / "fatf_baseline.yaml"
DEFAULT_SCHEMA = ROOT / "schema" / "data_model.yaml"
DEFAULT_POLICIES = ROOT / "policies"

PROFILE_PREFIX = "$profile."
_MISSING = object()


def read_yaml(path: Path) -> Any:
    with Path(path).open() as fh:
        return yaml.safe_load(fh)


# --------------------------------------------------------------------- profile
@dataclass
class Profile:
    profile_id: str
    name: str
    currency: str
    settings: dict[str, dict]
    path: Path | None = None
    version: int = 1

    @classmethod
    def load(cls, path: Path = DEFAULT_PROFILE) -> "Profile":
        data = read_yaml(path)
        for key in ("profile_id", "name", "currency", "settings"):
            if key not in data:
                raise ValueError(f"{path}: profile is missing '{key}'")
        for name, setting in data["settings"].items():
            if not isinstance(setting, dict) or "value" not in setting or "set_by" not in setting:
                raise ValueError(f"{path}: setting '{name}' needs 'value' and 'set_by'")
        return cls(data["profile_id"], data["name"], data["currency"], data["settings"], Path(path),
                   int(data.get("version", 1)))

    def lookup(self, ref: str) -> Any:
        """Resolve '$profile.setting[.key...]' to its value. Raises KeyError if absent."""
        path = ref[len(PROFILE_PREFIX):] if ref.startswith(PROFILE_PREFIX) else ref
        name, *rest = path.split(".")
        if name not in self.settings:
            raise KeyError(f"unknown profile setting '{name}'")
        setting = self.settings[name]
        if setting.get("enabled") is False or setting["value"] is None:
            raise KeyError(f"profile setting '{name}' is disabled or has no value")
        value = setting["value"]
        for part in rest:
            if not isinstance(value, dict) or part not in value:
                raise KeyError(f"profile setting '{name}' has no key '{part}'")
            value = value[part]
        return value

    def unit(self, ref: str) -> str | None:
        name = ref[len(PROFILE_PREFIX):].split(".")[0]
        return self.settings.get(name, {}).get("unit")


# ---------------------------------------------------------------- data model
@dataclass
class FieldSpec:
    name: str
    type: str
    required: bool = False
    values: list | None = None
    description: str = ""
    derived: bool = False


@dataclass
class EntitySpec:
    name: str
    key: str
    description: str
    fields: dict[str, FieldSpec]
    relations: dict[str, dict] = field(default_factory=dict)  # name -> {entity, via}


TYPES = {"string", "integer", "number", "boolean", "date", "datetime", "enum", "list"}


@dataclass
class DataModel:
    entities: dict[str, EntitySpec]
    path: Path | None = None

    @classmethod
    def load(cls, path: Path = DEFAULT_SCHEMA) -> "DataModel":
        data = read_yaml(path)
        entities: dict[str, EntitySpec] = {}
        for name, spec in data["entities"].items():
            fields = {}
            for fname, f in spec["fields"].items():
                if f["type"] not in TYPES:
                    raise ValueError(f"{path}: {name}.{fname} has unknown type {f['type']!r}")
                if f["type"] == "enum" and not f.get("values"):
                    raise ValueError(f"{path}: enum {name}.{fname} needs 'values'")
                fields[fname] = FieldSpec(fname, f["type"], bool(f.get("required")), f.get("values"),
                                          f.get("description", ""))
            if spec["key"] not in fields:
                raise ValueError(f"{path}: key {spec['key']!r} of {name} is not a field")
            entities[name] = EntitySpec(name, spec["key"], spec.get("description", ""), fields,
                                        spec.get("relations", {}) or {})
        for ent_name, feats in (data.get("derived_features") or {}).items():
            if ent_name not in entities:
                raise ValueError(f"{path}: derived features for unknown entity {ent_name}")
            for fname, f in feats.items():
                entities[ent_name].fields[fname] = FieldSpec(fname, f["type"], False, None,
                                                             f.get("definition", ""), derived=True)
        model = cls(entities, Path(path))
        for ent in entities.values():
            for rel, r in ent.relations.items():
                if r["entity"] not in entities:
                    raise ValueError(f"{path}: relation {ent.name}.{rel} points to unknown entity")
                if r["via"] not in ent.fields:
                    raise ValueError(f"{path}: relation {ent.name}.{rel} uses unknown field {r['via']}")
        return model

    def resolve(self, entity: str, path: str) -> FieldSpec:
        """Resolve 'field' or 'relation.field' (chains allowed) from an entity."""
        ent = self.entities[entity]
        *rels, last = path.split(".")
        for rel in rels:
            if rel not in ent.relations:
                raise KeyError(f"'{ent.name}' has no relation '{rel}'")
            ent = self.entities[ent.relations[rel]["entity"]]
        if last not in ent.fields:
            raise KeyError(f"'{ent.name}' has no field '{last}'")
        return ent.fields[last]


# ---------------------------------------------------------------- phase 3 settings
DEFAULT_PHASE3 = ROOT / "config" / "phase3.yaml"


@dataclass
class Phase3Config:
    """config/phase3.yaml: time split, measurement settings and gate targets."""
    data: dict
    path: Path | None = None

    @classmethod
    def load(cls, path: Path = DEFAULT_PHASE3) -> "Phase3Config":
        data = read_yaml(path) or {}
        splits = data.get("splits") or {}
        if set(splits) != {"train", "validation", "test"}:
            raise ValueError(f"{path}: splits must define train, validation and test")
        days = sorted((int(lo), int(hi), name) for name, (lo, hi) in splits.items())
        for (lo1, hi1, n1), (lo2, _, n2) in zip(days, days[1:]):
            if lo2 != hi1 + 1:
                raise ValueError(f"{path}: split {n2} must start the day after {n1} ends")
        if days[0][0] != 1:
            raise ValueError(f"{path}: the first split must start on day 1")
        return cls(data, Path(path))

    @property
    def splits(self) -> dict[str, tuple[int, int]]:
        return {k: (int(v[0]), int(v[1])) for k, v in self.data["splits"].items()}

    @property
    def history_days(self) -> int:
        return max(hi for _, hi in self.splits.values())

    def get(self, dotted: str, default: Any = _MISSING) -> Any:
        cur: Any = self.data
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                if default is _MISSING:
                    raise KeyError(f"{self.path}: no setting '{dotted}'")
                return default
            cur = cur[part]
        return cur

    def day_of(self, d: date, as_of: date) -> int:
        """Day number of a date: 1 = as_of minus history_days, history_days = as_of minus 1."""
        return (d - (as_of - timedelta(days=self.history_days))).days + 1

    def split_of(self, d: date, as_of: date) -> str | None:
        n = self.day_of(d, as_of)
        for name, (lo, hi) in self.splits.items():
            if lo <= n <= hi:
                return name
        return None

    def window(self, split: str, as_of: date) -> tuple[date, date]:
        """First and last date of a split (inclusive)."""
        lo, hi = self.splits[split]
        start = as_of - timedelta(days=self.history_days)
        return start + timedelta(days=lo - 1), start + timedelta(days=hi - 1)
