"""Sanctions name matching: customers and wire parties against sanctions_entries.csv.

A match above the threshold opens an alert for a person to review. It never sets
policy SAN-01's pass or fail; that stays with the rule.

Steps:
1. Clean-up: case, accents, punctuation, honorifics, company legal suffixes,
   repeated spaces; plus a "skeleton" that folds transliteration variants
   (ph/f, ks/x, kh/h, j/y, w/v, ...) so differently spelt names line up.
2. Score: the best of Jaro-Winkler on the whole name, token-sort similarity
   (word order ignored), word-by-word Jaro-Winkler, and a subset rule for a
   missing middle name, on the cleaned names and on their skeletons, against
   the entry's name and every alias.
3. Date of birth and country raise or lower the score.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta

from rapidfuzz import fuzz, process
from rapidfuzz.distance import DamerauLevenshtein, JaroWinkler

HONORIFICS = {"mr", "mrs", "ms", "miss", "mx", "dr", "prof", "sir", "dame", "lord", "lady", "sheikh", "shaikh",
              "haji", "hajji", "mme", "mlle", "herr", "frau", "sr", "sra", "jr", "snr", "jnr"}
SUFFIXES = {"ltd", "limited", "llc", "inc", "incorporated", "plc", "corp", "corporation", "co", "company", "gmbh",
            "ag", "sa", "sarl", "srl", "bv", "nv", "pty", "llp", "lp", "oy", "ab", "as", "spa", "kg"}
SKELETON = [("sch", "sh"), ("ph", "f"), ("ks", "x"), ("kh", "h"), ("ou", "u"), ("ie", "i"), ("th", "t"),
            ("ck", "k"), ("q", "k"), ("j", "y"), ("w", "v"), ("z", "s")]


def clean(name: str) -> str:
    """Lower case, no accents or punctuation, no honorifics or legal suffixes, single spaces."""
    s = unicodedata.normalize("NFKD", name)
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower()
    s = re.sub(r"[^a-z0-9 ]+", " ", s.replace("&", " and "))
    words = [w for w in s.split() if w not in HONORIFICS]
    while len(words) > 1 and words[-1] in SUFFIXES:
        words.pop()
    return " ".join(words)


def skeleton(cleaned: str) -> str:
    """Fold common transliteration differences so 'Mikhail' and 'Mihail', 'Yusuf' and 'Jusuf' line up."""
    s = cleaned
    for a, b in SKELETON:
        s = s.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", s)   # doubled letters count once


def _aligned(a: list[str], b: list[str]) -> float:
    """Average best word-to-word Jaro-Winkler, matching each word of the shorter name once."""
    if not a or not b:
        return 0.0
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    free = list(long_)
    total = 0.0
    for w in short:
        best = max(free, key=lambda x: JaroWinkler.normalized_similarity(w, x))
        total += JaroWinkler.normalized_similarity(w, best)
        free.remove(best)
    return total / len(short) * (len(short) / len(long_)) ** 0.5   # missing words cost something


def name_similarity(a: str, b: str) -> float:
    """0-1 similarity of two cleaned names (best of several measures, on spelling and skeleton)."""
    best = 0.0
    for x, y in ((a, b), (skeleton(a), skeleton(b))):
        tx, ty = x.split(), y.split()
        cands = [JaroWinkler.normalized_similarity(x, y), fuzz.token_sort_ratio(x, y) / 100, _aligned(tx, ty)]
        sx, sy = set(tx), set(ty)
        small = sx if len(sx) <= len(sy) else sy
        if len(small) >= 2 and (sx <= sy or sy <= sx) and sx != sy:
            cands.append(0.95)  # every word of the shorter name is in the longer one (a dropped middle name)
        best = max(best, *cands)
    return min(best, 1.0)


def explain_name(party: str, listed: str, via_alias: bool) -> str:
    a, b = clean(party), clean(listed)
    where = f"the listed alias '{listed}'" if via_alias else f"the listed name '{listed}'"
    ta, tb = a.split(), b.split()
    if a == b:
        return f"Exactly the same as {where} once case and punctuation are ignored"
    if sorted(ta) == sorted(tb):
        return f"Same names as {where}, in a different order"
    if len(ta) >= 2 and set(ta) < set(tb):
        missing = [w for w in tb if w not in ta]
        return f"Same first and last name as {where}; the middle name '{' '.join(missing).title()}' is missing"
    if len(ta) == len(tb):
        diffs = [(i, DamerauLevenshtein.distance(x, y)) for i, (x, y) in enumerate(zip(ta, tb)) if x != y]
        if len(diffs) == 1 and diffs[0][1] <= 2:
            i, n = diffs[0]
            part = "first name" if i == 0 else "surname" if i == len(ta) - 1 else "middle name"
            letters = "One-letter" if n == 1 else "Two-letter"
            return f"{letters} difference in the {part} from {where}"
    if skeleton(a) == skeleton(b):
        return f"Same as {where} spelt differently, as happens when a name is transliterated"
    if sorted(skeleton(a).split()) == sorted(skeleton(b).split()):
        return f"Same names as {where} in a different order, spelt slightly differently"
    return f"{name_similarity(a, b):.0%} similar to {where}"


@dataclass
class Entry:
    entry_id: str
    name: str
    names: list[tuple[str, bool]]   # (cleaned name, is alias), original kept in originals
    originals: dict[str, str]
    entity_type: str
    country: str | None
    dob: date | None
    list_name: str


def load_entries(ds) -> list[Entry]:
    out = []
    for e in ds.tables["sanctions_entries"]:
        names = [(clean(e["full_name"]), False)] + [(clean(a), True) for a in (e["aliases"] or [])]
        originals = {clean(e["full_name"]): e["full_name"], **{clean(a): a for a in (e["aliases"] or [])}}
        out.append(Entry(e["entry_id"], e["full_name"], names, originals, e["entity_type"], e.get("country"),
                         e.get("date_of_birth"), e["list_name"]))
    return out


def adjust(score: float, party_dob, entry_dob, party_country, entry_country, a: dict) -> tuple[float, list[str]]:
    notes = []
    if party_dob and entry_dob:
        if party_dob == entry_dob:
            score, _ = score + a["same_dob"], notes.append("same date of birth")
        elif party_dob.year == entry_dob.year:
            score, _ = score + a["same_year_other_day"], notes.append("same birth year, different day")
        else:
            score, _ = score + a["different_dob"], notes.append(
                f"different date of birth ({party_dob.isoformat()} against {entry_dob.isoformat()})")
    elif entry_dob:
        notes.append("no date of birth recorded to compare")
    if party_country and entry_country:
        if party_country == entry_country:
            score, _ = score + a["same_country"], notes.append(f"same country ({entry_country})")
        else:
            score, _ = score + a["different_country"], notes.append(
                f"different country ({party_country} against {entry_country})")
    return max(0.0, min(score, 1.0)), notes


def parties(ds, as_of: date, history_days: int = 90) -> list[dict]:
    """Everyone to screen: customers (dated when they joined, or the run date if earlier) and wire parties."""
    start = as_of - timedelta(days=history_days)
    out = []
    for c in ds.tables["customers"]:
        d = c["onboarded_date"] if c["onboarded_date"] >= start else as_of - timedelta(days=1)
        out.append({"kind": "customer", "entity": "customers", "record_id": c["customer_id"],
                    "customer_id": c["customer_id"], "name": c["full_name"], "dob": c.get("date_of_birth"),
                    "country": c["country"], "date": d,
                    "type": "entity" if c["customer_type"] == "business" else "individual"})
    for t in ds.tables["transactions"]:
        # wires screening already stopped (a true match blocked, or a match under review) need no second alert
        if t["screening_status"] in ("true_match_blocked", "potential_match_pending"):
            continue
        if t["type"] in ("wire_in", "wire_out") and t["counterparty_name"]:
            out.append({"kind": "wire", "entity": "transactions", "record_id": t["transaction_id"],
                        "customer_id": t["customer_id"], "name": t["counterparty_name"], "dob": None,
                        "country": t["counterparty_country"], "date": t["timestamp"].date(), "type": None})
    return out


def score_all(ds, cfg, as_of: date) -> list[dict]:
    """Every party's best candidate entry with its score and reasons (pairs above min_candidate)."""
    n = cfg.get("names")
    entries = load_entries(ds)
    flat = [(e, nm, alias) for e in entries for nm, alias in e.names]
    choices = [nm for _, nm, _ in flat]
    found = []
    ps = parties(ds, as_of)
    cleaned = {}
    for p in ps:
        cleaned.setdefault(p["name"], clean(p["name"]))
    names = list(cleaned)
    # fast pre-filter on whole-name similarity, then the detailed score on the few candidates
    pre = process.cdist([cleaned[x] for x in names], choices, scorer=fuzz.token_sort_ratio, workers=1) / 100
    jw = process.cdist([cleaned[x] for x in names], choices, scorer=JaroWinkler.normalized_similarity, workers=1)
    best_for: dict[str, list] = {}
    for i, nm in enumerate(names):
        idx = [j for j in range(len(choices)) if max(pre[i, j], jw[i, j]) >= n["min_candidate"] - 0.1]
        best_for[nm] = [(j, name_similarity(cleaned[nm], choices[j])) for j in idx]
    for p in ps:
        cands = [(j, s) for j, s in best_for[p["name"]] if s >= n["min_candidate"]]
        best = None
        for j, s in cands:
            e, nm, alias = flat[j]
            if p["type"] and p["type"] != e.entity_type:
                continue
            score, notes = adjust(s, p["dob"], e.dob, p["country"], e.country, n["adjust"])
            if best is None or score > best["score"]:
                best = {**p, "entry_id": e.entry_id, "entry_name": e.name, "list": e.list_name, "name_score": s,
                        "score": score, "reasons": [explain_name(p["name"], e.originals[nm], alias)] + notes}
        if best:
            found.append(best)
    return found


def choose_threshold(cands: list[dict], truth, splits: list[str], cfg) -> float:
    """Highest threshold that finds target_recall of the known name variants in these windows, less the margin."""
    n = cfg.get("names")
    want = {(lb["entity"], x) for s in splits
            for lb in truth.labels_where(typologies=["sanctions_name_variant"], split=s)
            for x in lb["record_ids"].split(";")}
    score = {(c["entity"], c["record_id"]): c["score"] for c in cands}
    found = sorted((score.get(k, 0.0) for k in want), reverse=True)
    if not found:
        return n["max_threshold"]
    k = max(1, -(-int(round(n["target_recall"] * len(found) * 1000)) // 1000))   # ceil without float noise
    thr = found[min(k, len(found)) - 1] - n["safety_margin"]
    return max(n["min_candidate"], min(thr, n["max_threshold"]))


def to_flags(cands: list[dict], threshold: float, version: str, lo: date, hi: date):
    from .flags import MLFlag
    flags = []
    for c in cands:
        if c["score"] < threshold or not (lo <= c["date"] <= hi):
            continue
        what = "Customer" if c["kind"] == "customer" else "Wire party"
        flags.append(MLFlag(
            f"NAME/{c['record_id']}/{c['entry_id']}", "name_match", c["entity"], c["record_id"], c["customer_id"],
            c["date"], round(c["score"], 4), round(threshold, 4), version,
            [f"{what} '{c['name']}' may be sanctions entry {c['entry_id']} '{c['entry_name']}' ({c['list']}), "
             f"score {c['score']:.2f}; a person must review it"] + c["reasons"],
            {"entry_id": c["entry_id"], "name_score": round(c["name_score"], 4), "party": c["kind"]}))
    return flags


def config_version(cfg) -> dict:
    import hashlib
    import json
    sha = hashlib.sha256(json.dumps(cfg.get("names"), sort_keys=True).encode()).hexdigest()
    return {"name": f"names-cfg{sha[:8]}", "sha256": sha}


def run(ds, cfg, truth, split: str = "test"):
    cands = score_all(ds, cfg, truth.as_of)
    thr = choose_threshold(cands, truth, cfg.get("names.tune_windows"), cfg)
    lo, hi = cfg.window(split, truth.as_of)
    v = config_version(cfg)
    flags = to_flags(cands, thr, v["name"], lo, hi)
    best = {}
    for c in cands:
        if lo <= c["date"] <= hi:
            best[c["customer_id"]] = max(best.get(c["customer_id"], 0.0), c["score"])
    return flags, cands, best, v, thr
