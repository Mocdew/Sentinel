"""Network analysis: mule rings and circular flows in the transaction graph.

Nodes are the bank's accounts plus external counterparties (keyed by account
number; name-only counterparties are weak nodes, ignored by cluster linking;
card merchants are left out). Edges are completed payments with amount and time.
A payment between two of our own accounts is recorded on both sides; it becomes
one edge, from the paying side.

Three detectors, all bounded and explained:
- cycles: money returns to its origin through 3-6 hops, each hop after the
  last, amounts roughly kept, within N days
- hubs: several new, low-history or pass-through accounts pay one account,
  which then sends most of it on (cross-border scores higher)
- clusters: new accounts linked by shared counterparties
"""
from __future__ import annotations

import hashlib
import json
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import networkx as nx

from ..config import Phase3Config
from ..data import Dataset
from .flags import MLFlag


@dataclass
class Edge:
    src: str
    dst: str
    ts: datetime
    amount: float
    txn: str
    type: str
    country: str | None
    cross_border: bool


def build_graph(ds: Dataset) -> nx.MultiDiGraph:
    accounts = {a["account_id"]: a for a in ds.tables["accounts"]}
    g = nx.MultiDiGraph()
    for aid, a in accounts.items():
        g.add_node(aid, kind="account", customer=a["customer_id"], opened=a["opened_date"])
    for t in ds.tables["transactions"]:
        if t["status"] != "completed" or not t["account_id"] or t["type"] == "card_payment":
            continue
        me, cp = t["account_id"], t["counterparty_account"]
        if cp in accounts:
            if t["direction"] == "in":
                continue  # the paying side's record is the edge
            other = cp
        elif cp:
            other = f"ext:{cp}"
            g.add_node(other, kind="external", country=t["counterparty_country"])
        elif t["counterparty_name"]:
            other = f"name:{t['counterparty_name']}"
            g.add_node(other, kind="name_only")
        elif t["type"] in ("cash_deposit", "cash_withdrawal"):
            other = "cash"
            g.add_node(other, kind="cash")
        else:
            continue
        src, dst = (me, other) if t["direction"] == "out" else (other, me)
        g.add_edge(src, dst, key=t["transaction_id"], edge=Edge(src, dst, t["timestamp"], t["amount"],
                                                                   t["transaction_id"], t["type"],
                                                                   t["counterparty_country"], t["cross_border"]))
    return g


def _edges(g, u=None, internal=False):
    it = g.out_edges(u, data="edge") if u is not None else g.edges(data="edge")
    for _, v, e in it:
        if not internal or g.nodes[v].get("kind") == "account":
            yield e


# ---------------------------------------------------------------- cycles
def find_cycles(g: nx.MultiDiGraph, cfg: dict) -> list[list[Edge]]:
    """Time-ordered cycles among our own accounts (depth-first, bounded by hops, days and amounts)."""
    c = cfg
    out_by_node: dict[str, list[Edge]] = defaultdict(list)
    for e in _edges(g, internal=True):
        if g.nodes[e.src].get("kind") == "account":
            out_by_node[e.src].append(e)
    for v in out_by_node.values():
        v.sort(key=lambda e: e.ts)
    times = {n: [e.ts for e in v] for n, v in out_by_node.items()}
    found, seen = [], set()

    def extend(path: list[Edge], start: Edge):
        last = path[-1]
        node = last.dst
        if node == start.src:
            if len(path) >= c["min_hops"]:
                if path[-1].amount >= (1 - c["total_tolerance"]) * start.amount:
                    key = frozenset(e.txn for e in path)
                    if key not in seen:
                        seen.add(key)
                        found.append(list(path))
            return
        if len(path) >= c["max_hops"]:
            return
        lst = out_by_node.get(node, [])
        i = bisect_right(times.get(node, []), last.ts)
        j = bisect_right(times.get(node, []), start.ts + timedelta(days=c["max_days"]))
        visited = {e.src for e in path}
        for e in lst[i:j]:
            if e.dst in visited and e.dst != start.src:
                continue
            if not ((1 - c["hop_tolerance"]) * last.amount <= e.amount <= 1.02 * last.amount):
                continue
            path.append(e)
            extend(path, start)
            path.pop()

    for node, lst in out_by_node.items():
        for e in lst:
            if e.amount >= c["min_amount"]:
                extend([e], e)
    return found


# ---------------------------------------------------------------- hubs
def find_hubs(g: nx.MultiDiGraph, cfg: dict) -> list[dict]:
    c = cfg
    hist: dict[str, list[datetime]] = defaultdict(list)           # every completed payment time per account
    ins: dict[str, list[Edge]] = defaultdict(list)
    outs: dict[str, list[Edge]] = defaultdict(list)
    for e in _edges(g):
        for n in (e.src, e.dst):
            if g.nodes[n].get("kind") == "account":
                hist[n].append(e.ts)
        if g.nodes[e.dst].get("kind") == "account":
            ins[e.dst].append(e)
        if g.nodes[e.src].get("kind") == "account":
            outs[e.src].append(e)
    for d in (hist, ins, outs):
        for v in d.values():
            v.sort(key=lambda x: x if isinstance(x, datetime) else x.ts)

    def feeder_reason(e: Edge) -> str | None:
        n = g.nodes[e.src]
        age = (e.ts.date() - n["opened"]).days
        if age <= c["new_account_days"]:
            return f"opened {age} days earlier"
        earlier = bisect_left(hist.get(e.src, []), e.ts)
        if earlier < c["low_history_txns"]:
            return f"only {earlier} earlier payments"
        got = sum(x.amount for x in ins.get(e.src, []) if e.ts - timedelta(hours=c["forward_hours"]) <= x.ts < e.ts)
        if got and e.amount >= c["forward_share"] * got:
            return f"passed on {e.amount / got:.0%} of what it had just received"
        return None

    hubs = []
    for hub, lst in list(ins.items()):
        feeders = [(e, why) for e in lst if g.nodes[e.src].get("kind") == "account" and (why := feeder_reason(e))]
        if len({e.src for e, _ in feeders}) < c["min_feeders"]:
            continue
        feeders.sort(key=lambda x: x[0].ts)
        used_until = None
        for i in range(len(feeders)):
            if used_until and feeders[i][0].ts <= used_until:
                continue
            group = [f for f in feeders[i:] if f[0].ts <= feeders[i][0].ts + timedelta(days=c["window_days"])]
            srcs = {}
            for e, why in group:
                srcs.setdefault(e.src, (e, why))
            if len(srcs) < c["min_feeders"]:
                continue
            last = max(e.ts for e, _ in group)
            paid_in = sum(e.amount for e, _ in group)
            payout = [x for x in outs.get(hub, []) if last < x.ts <= last + timedelta(days=c["payout_days"])
                      and x.dst not in srcs]
            sent = sum(x.amount for x in payout)
            if sent < c["min_out_share"] * paid_in:
                continue
            # the payments that took the payout over the line, in time order
            run, need = [], c["min_out_share"] * paid_in
            for x in payout:
                run.append(x)
                if sum(y.amount for y in run) >= need:
                    break
            hubs.append({"hub": hub, "feeders": list(srcs.values()), "paid_in": paid_in, "payout": run,
                         "first": group[0][0].ts, "last": last})
            used_until = last
    return hubs


# ---------------------------------------------------------------- clusters of linked new accounts
def find_clusters(g: nx.MultiDiGraph, cfg: dict) -> list[set[str]]:
    c = cfg
    links = nx.Graph()
    by_cp: dict[str, set[str]] = defaultdict(set)
    for e in _edges(g):
        for me, other in ((e.src, e.dst), (e.dst, e.src)):
            n = g.nodes[me]
            if n.get("kind") != "account" or g.nodes[other].get("kind") not in ("account", "external"):
                continue
            if (e.ts.date() - n["opened"]).days <= c["new_account_days"]:
                by_cp[other].add(me)
    for cp, members in by_cp.items():
        members = sorted(members)
        for a, b in zip(members, members[1:]):
            links.add_edge(a, b, via=cp)
    return [set(comp) for comp in nx.connected_components(links) if len(comp) >= c["min_size"]]


# ---------------------------------------------------------------- flags
def config_version(cfg: Phase3Config) -> dict:
    blob = json.dumps(cfg.get("network"), sort_keys=True).encode()
    sha = hashlib.sha256(blob).hexdigest()
    return {"name": f"network-cfg{sha[:8]}", "sha256": sha}


def _fmt_acct(g, a):
    return a.split(":", 1)[1] if ":" in a and g.nodes[a].get("kind") != "account" else a


def detect(ds: Dataset, cfg: Phase3Config) -> list[dict]:
    """Every structure found in the whole history, with its score and explanation."""
    net = cfg.get("network")
    s = net["score"]
    g = build_graph(ds)
    household = {c["customer_id"]: c.get("household_id") for c in ds.tables["customers"]}
    owner = lambda a: g.nodes[a]["customer"]

    def one_household(accts):
        hh = {household.get(owner(a)) for a in accts}
        return len(hh) == 1 and None not in hh

    found = []
    # cycles: merge cycles over the same accounts into one structure
    by_nodes: dict[frozenset, list[list[Edge]]] = defaultdict(list)
    for cyc in find_cycles(g, net["cycles"]):
        by_nodes[frozenset(e.src for e in cyc)].append(cyc)
    for nodes, cycles in by_nodes.items():
        cycles.sort(key=lambda c: c[0].ts)
        best = cycles[0]
        days = (best[-1].ts - best[0].ts).days
        back = best[-1].amount / best[0].amount
        score = s["base"] + s["cycle_back_95"] * (back >= 0.95) + s["cycle_fast_30d"] * (days <= 30) \
            + s["big_10k"] * (best[0].amount >= 10000)
        path = " → ".join([e.src for e in best] + [best[0].src])
        reasons = [f"{path} over {days} days: {best[0].amount:,.0f} out, {best[-1].amount:,.0f} back ({back:.0%})",
                   f"{len(best)} hops, each after the one before; no hop lost more than "
                   f"{max(1 - b.amount / a.amount for a, b in zip(best, best[1:])):.0%}"]
        if len(cycles) > 1:
            reasons.append(f"The same circle ran {len(cycles)} times")
        if one_household(nodes):
            score *= s["same_household"]
            reasons.append("All the accounts belong to one known household, which lowers the score")
        found.append({"type": "cycle", "accounts": [e.src for e in best], "score": min(score, 1.0),
                      "date": max(c[-1].ts for c in cycles).date(), "reasons": reasons,
                      "txns": [e.txn for c in cycles for e in c]})
    # hubs
    for h in find_hubs(g, net["hubs"]):
        hub, feeders, payout = h["hub"], h["feeders"], h["payout"]
        cross = [x for x in payout if x.cross_border]
        span = max(1, (h["last"] - h["first"]).days)
        lag = (payout[0].ts - h["last"]).days
        score = s["base"] + s["hub_cross_border"] * bool(cross) + s["hub_many_feeders_5"] * (len(feeders) >= 5) \
            + s["big_10k"] * (h["paid_in"] >= 10000)
        why = defaultdict(int)
        for _, w in feeders:
            why[w.split(" ")[0]] += 1
        kinds = {"opened": "new", "only": "with little history", "passed": "passing money straight on"}
        desc = ", ".join(f"{n} {kinds[k]}" for k, n in why.items())
        how = (f"wired {sum(x.amount for x in cross):,.0f} abroad ({', '.join(sorted({x.country for x in cross if x.country}))})"
               if cross else f"sent {sum(x.amount for x in payout):,.0f} on")
        downstream = [x.dst for x in payout if g.nodes[x.dst].get("kind") == "account"]
        reasons = [f"{len(feeders)} accounts ({desc}) paid {h['paid_in']:,.0f} into {hub} within {span} days",
                   f"{hub} then {how} {lag} days after the last of them",
                   "Feeders: " + "; ".join(f"{e.src} {w}" for e, w in feeders[:6]) + (" ..." if len(feeders) > 6 else "")]
        accts = [hub] + downstream + [e.src for e, _ in feeders]
        if one_household(accts):
            score *= s["same_household"]
            reasons.append("All the accounts belong to one known household, which lowers the score")
        found.append({"type": "hub", "accounts": accts, "score": min(score, 1.0), "date": payout[-1].ts.date(),
                      "reasons": reasons, "txns": [e.txn for e, _ in feeders] + [x.txn for x in payout]})
    # clusters of new accounts linked by what they share
    covered = {a for f in found for a in f["accounts"]}
    for comp in find_clusters(g, net["clusters"]):
        if comp <= covered:
            continue
        accts = sorted(comp)
        last = max(e.ts for a in accts for e in _edges(g, a))
        touch = defaultdict(set)   # counterparty -> cluster accounts that dealt with it
        for a in accts:
            for x in set(g.successors(a)) | set(g.predecessors(a)):
                if g.nodes[x].get("kind") in ("account", "external"):
                    touch[x].add(a)
        shared = {x for x, who in touch.items() if len(who) >= 2}
        reasons = [f"{len(accts)} new accounts ({', '.join(accts[:6])}{' ...' if len(accts) > 6 else ''}) "
                   f"are linked through counterparties they share",
                   f"Shared counterparties: {', '.join(sorted(_fmt_acct(g, x) for x in shared)[:4]) or 'see the accounts'}"]
        found.append({"type": "cluster", "accounts": accts, "score": s["base"], "date": last.date(),
                      "reasons": reasons, "txns": []})
    for f in found:
        f["customers"] = list(dict.fromkeys(owner(a) for a in f["accounts"]))
    return [f for f in found if f["score"] >= s["min_score"] - 1e-9]


def to_flags(structures: list[dict], version: str, threshold: float, lo: date | None = None,
             hi: date | None = None) -> list[MLFlag]:
    """One flag per customer in each structure dated inside [lo, hi]; they share the structure's reasons."""
    flags = []
    for i, s in enumerate(sorted(structures, key=lambda s: (s["date"], s["accounts"][0]))):
        if (lo and s["date"] < lo) or (hi and s["date"] > hi):
            continue
        group = f"NET{i:04d}"
        role = {"cycle": "in a circle of payments", "hub": "in a hub-and-feeder pattern", "cluster": "in a linked group"}
        for k, cid in enumerate(s["customers"]):
            flags.append(MLFlag(f"{group}/{cid}", "network", "accounts", s["accounts"][min(k, len(s["accounts"]) - 1)],
                                cid, s["date"], round(s["score"], 4), threshold, version,
                                [f"Customer is one of {len(s['customers'])} {role[s['type']]}"] + s["reasons"],
                                {"group": group, "type": s["type"], "accounts": s["accounts"]}))
    return flags


def run(ds: Dataset, cfg: Phase3Config, as_of: date, split: str = "test"):
    lo, hi = cfg.window(split, as_of)
    structures = detect(ds, cfg)
    v = config_version(cfg)
    flags = to_flags(structures, v["name"], cfg.get("network.score.min_score"), lo, hi)
    best = {}
    for s in structures:
        if lo <= s["date"] <= hi:
            for c in s["customers"]:
                best[c] = max(best.get(c, 0.0), s["score"])
    return flags, structures, best, v


def detect_on_transactions(transactions: list[dict], cfg: Phase3Config) -> list[dict]:
    """Run the detectors on bare transactions (e.g. the IBM benchmark): accounts made up from the payments."""
    from types import SimpleNamespace
    first = {}
    for t in transactions:
        first[t["account_id"]] = min(first.get(t["account_id"], t["timestamp"]), t["timestamp"])
    accounts = [{"account_id": a, "customer_id": a, "opened_date": ts.date()} for a, ts in first.items()]
    customers = [{"customer_id": a, "household_id": None} for a in first]
    ds = SimpleNamespace(tables={"accounts": accounts, "customers": customers, "transactions": transactions})
    return detect(ds, cfg)
