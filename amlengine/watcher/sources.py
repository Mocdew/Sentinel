"""The watcher's configuration: sources, fetch limits and obligation matching."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..config import ROOT, read_yaml

DEFAULT_WATCHER = ROOT / "config" / "watcher.yaml"
PARSERS = {"country_list", "un_xml", "publications"}
FORMATS = {"html", "xml", "rss"}


@dataclass
class Source:
    id: str
    title: str
    url: str
    format: str
    parser: str
    feeds: dict
    min_items: int = 1
    section: str | None = None
    policies: list[str] = field(default_factory=list)
    fatf: list[str] = field(default_factory=list)

    def offline_path(self, folder: Path) -> Path:
        return Path(folder) / f"{self.id}.{self.format}"


@dataclass
class WatcherConfig:
    sources: list[Source]
    fetch: dict
    obligations: dict
    state_dir: Path
    drafts_dir: Path
    path: Path | None = None

    @classmethod
    def load(cls, path: Path = DEFAULT_WATCHER, *, state_dir: Path | None = None,
             drafts_dir: Path | None = None) -> "WatcherConfig":
        data = read_yaml(path)
        sources, seen = [], set()
        for raw in data.get("sources") or []:
            missing = [k for k in ("id", "title", "url", "format", "parser", "feeds") if k not in raw]
            if missing:
                raise ValueError(f"{path}: source {raw.get('id', '?')} is missing {', '.join(missing)}")
            if raw["parser"] not in PARSERS:
                raise ValueError(f"{path}: source {raw['id']}: unknown parser '{raw['parser']}'")
            if raw["format"] not in FORMATS:
                raise ValueError(f"{path}: source {raw['id']}: unknown format '{raw['format']}'")
            if raw["id"] in seen:
                raise ValueError(f"{path}: source id {raw['id']} appears twice")
            seen.add(raw["id"])
            sources.append(Source(**{k: raw[k] for k in raw if k in Source.__dataclass_fields__}))
        base = Path(path).resolve().parents[1]
        return cls(sources, data.get("fetch") or {}, data.get("obligations") or {},
                   Path(state_dir) if state_dir else base / data.get("state_dir", "watch"),
                   Path(drafts_dir) if drafts_dir else base / data.get("drafts_dir", "policies/drafts"),
                   Path(path))

    def source(self, source_id: str) -> Source:
        for s in self.sources:
            if s.id == source_id:
                return s
        raise KeyError(f"no source '{source_id}' in the watcher config")
