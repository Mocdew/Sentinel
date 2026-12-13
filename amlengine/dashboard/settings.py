"""Dashboard settings from config/dashboard.yaml, with paths made absolute."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..config import ROOT, read_yaml

DEFAULT_DASHBOARD = ROOT / "config" / "dashboard.yaml"


@dataclass
class Settings:
    database_url: str
    users_file: Path
    reports_dir: Path
    data_dir: Path
    export_dir: Path
    evidence_connector: str
    roles: dict
    root: Path = ROOT
    audit_path: Path = ROOT / "audit" / "audit_log.jsonl"
    policies_dir: Path = ROOT / "policies"
    profile_path: Path = ROOT / "profiles" / "fatf_baseline.yaml"
    schema_path: Path = ROOT / "schema" / "data_model.yaml"
    watcher_path: Path = ROOT / "config" / "watcher.yaml"
    phase3_path: Path = ROOT / "config" / "phase3.yaml"
    watch_state: Path | None = None
    extra: dict = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path = DEFAULT_DASHBOARD, root: Path = ROOT, **overrides) -> "Settings":
        d = read_yaml(path)

        def p(v):
            v = Path(v)
            return v if v.is_absolute() else root / v

        url = d["database_url"]
        if url.startswith("sqlite:///") and not url.startswith("sqlite:////") and url != "sqlite:///:memory:":
            url = "sqlite:///" + str(p(url[len("sqlite:///"):]))
        s = cls(url, p(d["users_file"]), p(d["reports_dir"]), p(d["data_dir"]), p(d["export_dir"]),
                d.get("evidence_connector", "file_export"), d["roles"], root=root,
                extra={"session_minutes": d.get("session_minutes", 30),
                       "demo_accounts": d.get("demo_accounts") or []})
        for k, v in overrides.items():
            setattr(s, k, v)
        return s
