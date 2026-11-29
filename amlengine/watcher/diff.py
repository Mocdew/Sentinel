"""What changed: a source's new reading compared with what the system holds now.

Country lists are compared with the live profile setting they feed, so the first
check, or a change made by hand, still shows up. Sanctions lists are compared with
the live reference list. Publications are compared with the last saved copy (the
first check only records a baseline, so years of old publications don't flood the queue).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from .countries import name_of
from .obligations import Obligation, extract, matches

ENTRY_FIELDS = ("full_name", "aliases", "entity_type", "country", "date_of_birth", "listed_date")


@dataclass
class Change:
    source_id: str
    kind: str     # country_added | country_removed | list_loaded | entry_added | entry_removed | entry_amended
                  # | obligation | publication_unmatched
    key: str      # country code, entry id, setting name or publication id
    summary: str
    before: object = None
    after: object = None
    evidence: str = ""   # the source text the change rests on
    link: str = ""
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def country_changes(source, parsed: dict, current: list[str]) -> list[Change]:
    new, old = set(parsed["items"]), set(current or [])
    out = []
    for code in sorted(new - old):
        out.append(Change(source.id, "country_added", code, f"{name_of(code)} ({code}) is now on: {source.title}",
                          sorted(old), sorted(old | {code}),
                          f"Listed on the page as \"{parsed['names'].get(code, name_of(code))}\"", source.url))
    for code in sorted(old - new):
        out.append(Change(source.id, "country_removed", code, f"{name_of(code)} ({code}) is no longer on: {source.title}",
                          sorted(old), sorted(old - {code}), "No longer listed on the page", source.url))
    return out


def _same(a: dict, b: dict) -> bool:
    return all(sorted(a.get(f) or []) == sorted(b.get(f) or []) if f == "aliases" else (a.get(f) or "") == (b.get(f) or "")
               for f in ENTRY_FIELDS)


def entry_changes(source, parsed: dict, current: dict[str, dict] | None) -> list[Change]:
    new = parsed["items"]
    if current is None:
        return [Change(source.id, "list_loaded", source.feeds["list"],
                       f"First copy of {source.title}: {len(new)} entries to load", None, len(new),
                       f"{len(new)} entries in the published list" +
                       (f" generated on {parsed['generated_on']}" if parsed.get("generated_on") else ""), source.url)]
    out = []
    for ref in sorted(set(new) - set(current)):
        e = new[ref]
        out.append(Change(source.id, "entry_added", ref, f"New entry {ref}: {e['full_name']}", None, e,
                          f"{e['full_name']} ({e['entity_type']}), listed on {e['listed_date'] or 'an unstated date'}",
                          source.url))
    for ref in sorted(set(current) - set(new)):
        e = current[ref]
        out.append(Change(source.id, "entry_removed", ref, f"Entry {ref} removed: {e['full_name']}", e, None,
                          f"{e['full_name']} no longer appears in the published list", source.url))
    for ref in sorted(set(new) & set(current)):
        if not _same(new[ref], current[ref]):
            fields = [f for f in ENTRY_FIELDS if not _same({f: new[ref].get(f)}, {f: current[ref].get(f)})]
            out.append(Change(source.id, "entry_amended", ref, f"Entry {ref} amended: {', '.join(fields)}",
                              current[ref], new[ref],
                              "; ".join(f"{f}: {current[ref].get(f) or '-'} -> {new[ref].get(f) or '-'}" for f in fields),
                              source.url, {"fields": fields}))
    return out


def publication_changes(source, parsed: dict, previous: dict | None, obligations_cfg: dict,
                        profile) -> tuple[list[Change], list[dict]]:
    """Changes from new publications, plus a note for every new publication read (for the run report)."""
    if previous is None:
        return [], [{"id": "-", "title": f"baseline recorded: {len(parsed['items'])} publications", "result": "baseline"}]
    seen = set(previous.get("items", {}))
    words = obligations_cfg.get("obligation_words", [])
    settings = obligations_cfg.get("settings", {})
    changes, notes = [], []
    for pid, item in parsed["items"].items():
        if pid in seen:
            continue
        obs: list[Obligation] = extract(f"{item['title']}. {item['text']}", words)
        result = []
        unmatched: list[Obligation] = []
        for ob in obs:
            names = matches(ob, settings)
            if not names:
                unmatched.append(ob)
            for name in names:
                current = profile.settings.get(name, {}).get("value")
                if current == ob.value:
                    result.append(f"{name}: confirms current value {current}")
                    continue
                changes.append(Change(source.id, "obligation", name,
                                      f"{item['title']}: {name} {current} -> {ob.value} {ob.unit}", current, ob.value,
                                      ob.sentence, item["link"], {"publication": item["title"], "phrase": ob.phrase,
                                                                  "unit": ob.unit, "publication_id": pid}))
                result.append(f"{name}: {current} -> {ob.value}")
        if unmatched:
            changes.append(Change(source.id, "publication_unmatched", pid,
                                  f"{item['title']}: obligation(s) that match no current policy or setting", None, None,
                                  " ".join(dict.fromkeys(o.sentence for o in unmatched)), item["link"],
                                  {"publication": item["title"], "date": item.get("date", ""),
                                   "obligations": [{"phrase": o.phrase, "value": o.value, "unit": o.unit,
                                                    "sentence": o.sentence} for o in unmatched]}))
            result.append(f"{len(unmatched)} obligation(s) with no matching setting")
        notes.append({"id": pid, "title": item["title"],
                      "result": "; ".join(result) if result else "read, no numbered obligations found"})
    return changes, notes
