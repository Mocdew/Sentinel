"""Phase 3 plants: varied suspicious patterns, legitimate look-alikes (decoys) and an alert history.

Every plant is made on fresh customers and embedded in their ordinary activity,
then checked straight away against the detection rules (TM-01 structuring,
TM-02 pass-through). A plant must trip exactly the rules its labels say it trips:
otherwise it is rolled back and drawn again. The final whole-dataset check in
Generator._verify stays the last word.

Labels say what is really going on (ground_truth) separately from what the
rules should do (expected_outcome):
- suspicious + detect: laundering no single rule is meant to catch (ML targets)
- suspicious + fail:   laundering a rule does catch
- legitimate + clear:  a look-alike no rule flags (measures ML false positives)
- legitimate + fail:   a look-alike a rule flags anyway (a rule false positive)
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

SPLIT_CYCLE = ["train", "train", "train", "validation", "test"]

# Spelling changes typical of transliteration into Latin script (applied to every occurrence).
TRANSLIT = [("ph", "f"), ("f", "ph"), ("ks", "x"), ("x", "ks"), ("ou", "u"), ("kh", "h"), ("sh", "sch"),
            ("j", "y"), ("y", "j"), ("ie", "i"), ("v", "w"), ("w", "v"), ("q", "k"), ("k", "kh"),
            ("z", "s"), ("th", "t")]
VARIANT_KINDS = ["typo", "transliteration", "swapped_order", "dropped_middle", "alias_variant"]
VOWELS, CONSONANTS = "aeiou", "bcdfghklmnprstvz"

SUSPICIOUS_SCENARIO = {"mule_ring": "rapid_movement", "circular_flow": "unusual_volume",
                       "sanctions_name_variant": "name_screening", "structuring": "large_cash",
                       "structuring_evasive": "large_cash", "pass_through": "rapid_movement",
                       "pass_through_evasive": "rapid_movement"}
DECOY_SCENARIO = {"decoy_payroll": "unusual_volume", "decoy_family": "rapid_movement",
                  "decoy_seasonal_cash": "large_cash", "decoy_namesake": "name_screening",
                  "decoy_property_sale": "rapid_movement", "decoy_group_collection": "unusual_volume"}
SCENARIOS = ["large_cash", "high_risk_country", "rapid_movement", "unusual_volume", "name_screening"]


def _cap(tokens: list[str]) -> str:
    return " ".join(t.capitalize() for t in tokens)


def typo(r, tokens: list[str]) -> list[str]:
    """One keyboard-style slip in one word (never the first letter)."""
    tokens = list(tokens)
    for _ in range(50):
        i = r.choice([k for k, t in enumerate(tokens) if len(t) >= 3] or [0])
        t = tokens[i]
        pos = r.randint(1, len(t) - 1)
        op = r.choice(["substitute", "delete", "double", "swap"])
        if op == "substitute":
            pool = VOWELS if t[pos] in VOWELS else CONSONANTS
            new = t[:pos] + r.choice([c for c in pool if c != t[pos]]) + t[pos + 1:]
        elif op == "delete" and len(t) > 3:
            new = t[:pos] + t[pos + 1:]
        elif op == "double":
            new = t[:pos] + t[pos] + t[pos:]
        elif op == "swap" and pos < len(t) - 1:
            new = t[:pos] + t[pos + 1] + t[pos] + t[pos + 2:]
        else:
            continue
        if new != t:
            tokens[i] = new
            return tokens
    raise RuntimeError("could not make a typo")


def make_variant(r, entry: dict, kind: str) -> str | None:
    """A spelling of a sanctions entry's name that an exact-match screen would miss."""
    toks = entry["full_name"].lower().split()
    if kind == "typo":
        return _cap(typo(r, toks))
    if kind == "transliteration":
        rules = [(a, b) for a, b in TRANSLIT if any(a in t for t in toks)]
        if not rules:
            return None
        a, b = r.choice(rules)
        return _cap([t.replace(a, b) for t in toks])
    if kind == "swapped_order":
        return _cap([toks[-1]] + toks[:-1])  # surname first
    if kind == "dropped_middle":
        return _cap([toks[0], toks[-1]]) if len(toks) >= 3 else None
    if kind == "alias_variant":
        if not entry["aliases"]:
            return None
        return _cap(typo(r, r.choice(entry["aliases"]).lower().split()))
    raise ValueError(kind)


class Phase3Plants:
    """Mixed into Generator. Uses its factories (customer, account, txn, wire, activity)."""

    # ------------------------------------------------------------ dates and splits
    def _d(self, day: int) -> date:
        return self.start + timedelta(days=day - 1)

    def _split_of(self, d: date) -> str | None:
        return self.phase3.split_of(d, self.as_of)

    def _splits_for(self, n: int, allowed: list[str] | None = None) -> list[str]:
        seq = [SPLIT_CYCLE[i % 5] for i in range(n)]
        if allowed:
            seq = [s if s in allowed else allowed[i % len(allowed)] for i, s in enumerate(seq)]
        self.r.shuffle(seq)
        return seq

    def _day_in(self, split: str, lo_min: int = 1, hi_max: int | None = None) -> date:
        lo, hi = self.phase3.splits[split]
        lo, hi = max(lo, lo_min), min(hi, hi_max or self.days)
        if lo > hi:
            lo = hi
        return self._d(self.r.randint(lo, hi))

    # ------------------------------------------------------------ plant, check, roll back
    def _attempt(self, what: str, plant, *args, tries: int = 120) -> None:
        for _ in range(tries):
            snap = (len(self.customers), len(self.accounts), len(self.txns), len(self.labels3), set(self._names))
            self._snap = snap
            expected = plant(*args)
            if expected is not None and self._rule_hits(snap) == expected:
                self.plant_customers.update(c["customer_id"] for c in self.customers[snap[0]:])
                return
            del self.customers[snap[0]:], self.accounts[snap[1]:], self.txns[snap[2]:], self.labels3[snap[3]:]
            self._names = snap[4]
        raise RuntimeError(f"could not plant {what} without tripping a rule by accident")

    def _new_txns(self, snap=None) -> list[dict]:
        return self.txns[(snap or self._snap)[2]:]

    def _rule_hits(self, snap) -> dict[str, set]:
        """TM-01 and TM-02 results for the records added since the snapshot."""
        new_tx = self._new_txns(snap)
        accounts = {a["account_id"]: a for a in self.accounts[snap[1]:]}
        by_acct: dict[str, list] = {}
        by_cust: dict[str, list] = {}
        for t in new_tx:
            if t["counterparty_country"] in self.hr:
                raise RuntimeError("a phase 3 plant used a high-risk country")
            if t["account_id"] and t["account_id"] not in accounts:
                raise RuntimeError("a phase 3 plant touched an existing account")
            by_cust.setdefault(t["customer_id"], []).append(t)
            if t["account_id"]:
                by_acct.setdefault(t["account_id"], []).append(t)
        since = self.end - timedelta(days=30)
        tm02 = set()
        for aid, tx in by_acct.items():
            inflow = sum(t["amount"] for t in tx if t["direction"] == "in" and t["status"] == "completed"
                         and t["timestamp"] >= since)
            if accounts[aid]["status"] != "closed" and inflow >= self.pt_min_30d and self._max_ratio(tx, since) >= self.pt_ratio:
                tm02.add(aid)
        tm01 = set()
        for tx in by_cust.values():
            tm01 |= set(self._tm01_failing([t for t in tx if t["type"] == "cash_deposit"]))
        return {"tm01": tm01, "tm02": tm02}

    def _tm01_failing(self, deposits: list[dict]) -> list[str]:
        window = timedelta(days=self.struct_window)
        near = sorted((t for t in deposits if self.near_lo <= t["amount"] < self.near_hi), key=lambda t: t["timestamp"])
        return [d["transaction_id"] for i, d in enumerate(near)
                if sum(1 for e in near[: i + 1] if d["timestamp"] - e["timestamp"] < window) > self.struct_max]

    def _quiet_inflow_time(self, acct: dict, amount: float, days: list[date]) -> datetime | None:
        """A time on one of these days when an incoming payment can't look like a pass-through."""
        mine = [t for t in self._new_txns() if t["account_id"] == acct["account_id"]]
        for _ in range(30):
            when = self._at(self.r.choice(days), 9, 16)
            probe = mine + [{"timestamp": when, "direction": "in", "amount": amount, "status": "completed"}]
            if self._max_ratio(probe) <= 0.7:
                return when
        return None

    # ------------------------------------------------------------ small factories
    def _holder(self, *, ctype="individual", opened: date, activity=True, wires=True, name: str | None = None,
                **kw) -> tuple[dict, dict]:
        opened = min(opened, self._ago(1))
        onboarded = kw.pop("onboarded", None) or opened - timedelta(days=self.r.randint(0, 20))
        c = self.customer(ctype=ctype, onboarded=onboarded, **kw)
        if name:
            self._names.add(name)
            c["full_name"] = name
        a = self.account(c, opened=opened)
        if activity:
            self.activity(c, a, wires=wires)
        return c, a

    def _move(self, sc, sa, dc, da, when: datetime, amount: float) -> tuple[dict, dict]:
        """A payment between two of the bank's own accounts: one record on each side."""
        out = self.txn(sc, sa, when, "transfer_out", amount, counterparty_name=dc["full_name"],
                       counterparty_account=da["account_id"], counterparty_country=self.home)
        inn = self.txn(dc, da, when, "transfer_in", amount, counterparty_name=sc["full_name"],
                       counterparty_account=sa["account_id"], counterparty_country=self.home)
        return out, inn

    def _ext(self, c, a, when, ttype: str, amount: float, name: str | None = None, account: str | None = None):
        """A payment to or from an account at another bank in the home country."""
        return self.txn(c, a, when, ttype, amount, counterparty_name=name or self._person_cp(),
                        counterparty_account=account or self._iban(self.home), counterparty_country=self.home)

    def label3(self, typology, entity, outcome, record_ids, description, *, truth, event: date, customers,
               policy=None, check=None, related=None, scenario=None, txns=()):
        from .generator import Label
        lb = Label(typology, policy, check, entity, outcome, list(record_ids), list(related or record_ids), description,
                   ground_truth=truth, event_date=event, customers=list(customers),
                   scenario=scenario, txn_ids=[t["transaction_id"] for t in txns])
        self.labels3.append(lb)
        return lb

    # ------------------------------------------------------------ build
    def plant_phase3(self) -> None:
        from .generator import FOREIGN
        self._foreign = FOREIGN
        self._extend_sanctions()
        for s in self._splits_for(25):
            self._attempt("mule ring", self._plant_mule_ring, s)
        for s in self._splits_for(25):
            self._attempt("circular flow", self._plant_circular, s)
        kinds = [VARIANT_KINDS[i % 5] for i in range(25)]
        places = ["customer"] * 15 + ["wire"] * 10
        self.r.shuffle(places)
        for s, kind, place in zip(self._splits_for(25), kinds, places):
            self._attempt("name variant", self._plant_name_variant, s, kind, place)
        for s in self._splits_for(10):
            self._attempt("structuring", self._plant_structuring, s)
        for i, s in enumerate(self._splits_for(12)):
            self._attempt("evasive structuring", self._plant_structuring_evasive, s, ["below_band", "spaced", "smurfing"][i % 3])
        for s in self._splits_for(8, allowed=["validation", "test"]):
            self._attempt("pass-through", self._plant_pass_through, s)
        for i, s in enumerate(self._splits_for(12)):
            kind = ["partial", "slow", "split", "old"][i % 4]
            self._attempt("evasive pass-through", self._plant_pass_through_evasive, "train" if kind == "old" else s, kind)
        # decoys: legitimate activity that looks suspicious
        for s in self._splits_for(8):
            self._attempt("payroll decoy", self._plant_payroll, s)
        for s in self._splits_for(10):
            self._attempt("family decoy", self._plant_family, s)
        for i, s in enumerate(self._splits_for(8)):
            self._attempt("seasonal cash decoy", self._plant_seasonal, s, i < 3)
        used: set[str] = set()
        for s in self._splits_for(10):
            self._attempt("namesake decoy", self._plant_namesake, s, used)
        for s in self._splits_for(4, allowed=["validation", "test"]):
            self._attempt("property sale decoy", self._plant_property_sale, s)
        for s in self._splits_for(6):
            self._attempt("group collection decoy", self._plant_group_collection, s)

    def _extend_sanctions(self) -> None:
        """Dates of birth for listed individuals, plus ten entries with a middle name."""
        r = self.r
        for e in self.sanctions:
            e["date_of_birth"] = (date(r.randint(1950, 1995), r.randint(1, 12), r.randint(1, 28))
                                  if e["entity_type"] == "individual" else None)
        names = {e["full_name"] for e in self.sanctions}
        while len(self.sanctions) < 40:
            name = f"{self._invented(2)} {self._invented(2)} {self._invented(2)}"
            if name in names:
                continue
            names.add(name)
            self.sanctions.append({"entry_id": self._tmp("S"), "list_name": "SYNTHETIC-UN", "full_name": name,
                                   "aliases": [" ".join(reversed(name.split(" ")))] if r.random() < 0.5 else [],
                                   "entity_type": "individual", "country": r.choice(self._foreign + self.hr),
                                   "date_of_birth": date(r.randint(1950, 1995), r.randint(1, 12), r.randint(1, 28)),
                                   "listed_date": self._ago(r.randint(30, 3000))})

    def _safe_country(self, country: str | None) -> str:
        return country if country and country not in self.hr and country != self.home else self.r.choice(self._foreign)

    # ------------------------------------------------------------ suspicious patterns
    def _plant_mule_ring(self, split: str):
        r = self.r
        n, span = r.randint(3, 10), r.randint(2, 14)
        lag_h = r.randint(50, 240)
        mode = r.choices(["wire", "cash", "second_hub"], [0.5, 0.25, 0.25])[0]
        tail = int(lag_h / 24) + (7 if mode == "second_hub" else 5)
        end_target = self._day_in(split, lo_min=span + tail + 8)
        first = end_target - timedelta(days=span + tail)
        hub_c, hub = self._holder(opened=first - timedelta(days=r.randint(30, 400)), activity=r.random() < 0.6)
        mules, forwards, young, total = [], [], 0, 0.0
        for _ in range(n):
            day = first + timedelta(days=r.randint(0, span))
            age = r.randint(5, 45) if r.random() < 0.7 else r.randint(46, 200)
            young += age <= 45
            mc, ma = self._holder(opened=day - timedelta(days=age), activity=age > 30 or r.random() < 0.5)
            k = r.randint(1, 4)
            base = r.uniform(400, 4000) / max(1.0, k / 2)
            ins = [self._ext(mc, ma, self._at(day - timedelta(days=r.randint(0, min(2, age - 1))), 7, 20), "transfer_in",
                             base * r.uniform(0.6, 1.4)) for _ in range(k)]
            got = sum(t["amount"] for t in ins)
            when = max(t["timestamp"] for t in ins) + timedelta(hours=r.randint(1, 72))
            o, _ = self._move(mc, ma, hub_c, hub, when, got * r.uniform(0.85, 0.99))
            mules.append((mc, ma))
            forwards.append(o)
            total += o["amount"]
        out_at = max(t["timestamp"] for t in forwards) + timedelta(hours=lag_h)
        extra = []
        if mode == "wire":
            cash_out = [self.wire(hub_c, hub, out_at, "out", total * r.uniform(0.88, 0.97), self._client_name(),
                                  r.choice(self._foreign))]
            how = "wired it abroad"
        elif mode == "cash":
            k, share = r.randint(2, 5), r.uniform(0.85, 0.95)
            cash_out = [self.txn(hub_c, hub, out_at + timedelta(hours=26 * j + r.randint(0, 6)), "cash_withdrawal",
                                 total * share / k, channel="branch") for j in range(k)]
            how = f"took it out in {k} cash withdrawals"
        else:
            h2c, h2 = self._holder(opened=first - timedelta(days=r.randint(30, 300)), activity=r.random() < 0.5)
            o, _ = self._move(hub_c, hub, h2c, h2, out_at, total * r.uniform(0.95, 0.99))
            w = self.wire(h2c, h2, out_at + timedelta(hours=r.randint(50, 144)), "out", o["amount"] * r.uniform(0.9, 0.97),
                          self._client_name(), r.choice(self._foreign))
            cash_out, extra = [o, w], [(h2c, h2)]
            how = "passed it to a second account, which wired it abroad"
        end = max(t["timestamp"] for t in cash_out)
        if end >= self.end or self._split_of(end.date()) != split:
            return None
        # Rules may catch some fast mules (TM-02); those records are labelled as caught.
        hits = self._rule_hits(self._snap)
        mule_ids = {ma["account_id"] for _, ma in mules}
        if hits["tm01"] or not hits["tm02"] <= mule_ids:
            return None
        accts = [hub] + [a for _, a in extra] + [a for _, a in mules]
        custs = [hub_c] + [c for c, _ in extra] + [c for c, _ in mules]
        lb = self.label3("mule_ring", "accounts", "detect", [a["account_id"] for a in accts],
                         f"{n} mule accounts ({young} under 46 days old) forwarded {total:,.0f} to a hub account "
                         f"over {span} days; the hub {how} {lag_h // 24} days later",
                         truth="suspicious", event=end.date(), customers=[c["customer_id"] for c in custs],
                         related=[a["account_id"] for a in accts] + [c["customer_id"] for c in custs],
                         scenario="rapid_movement", txns=forwards + cash_out)
        for aid in sorted(hits["tm02"]):
            owner = next(c for c, a in mules if a["account_id"] == aid)
            self.label3("mule_ring", "accounts", "fail", [aid],
                        "Mule account in a ring passed a payment straight through within 48 hours",
                        policy="TM-02", check="inflows-not-passed-through", truth="suspicious", event=end.date(),
                        customers=[owner["customer_id"]], scenario="rapid_movement")
        return hits

    def _plant_circular(self, split: str):
        r = self.r
        k, biz = r.randint(3, 6), r.random() < 0.7
        lags = [r.randint(56, 240) for _ in range(k)]
        loops = 2 if r.random() < 0.2 else 1
        gap = r.randint(5, 15)
        length = int(sum(lags) / 24 * loops) + (gap if loops == 2 else 0) + 1
        end_target = self._day_in(split, lo_min=length + 6)
        t = datetime.combine(end_target - timedelta(days=length), datetime.min.time()) + timedelta(hours=r.randint(8, 16))
        ring = [self._holder(ctype="business" if biz else "individual", opened=t.date() - timedelta(days=r.randint(60, 1500)))
                for _ in range(k)]
        hops, firsts, backs = [], [], []
        for loop in range(loops):
            amt = r.uniform(3000, 60000)
            firsts.append(amt)
            for i in range(k):
                (sc, sa), (dc, da) = ring[i], ring[(i + 1) % k]
                o, _ = self._move(sc, sa, dc, da, t, amt)
                hops.append(o)
                if i < k - 1:
                    amt *= r.uniform(0.95, 0.99)
                t += timedelta(hours=lags[i] + r.randint(-6, 6))
            backs.append(amt)
            t += timedelta(days=gap)
        end = hops[-1]["timestamp"]
        if end >= self.end or self._split_of(end.date()) != split:
            return None
        days = (end - hops[0]["timestamp"]).days
        who = "businesses" if biz else "people"
        twice = ", twice" if loops == 2 else ""
        self.label3("circular_flow", "accounts", "detect", [a["account_id"] for _, a in ring],
                    f"Money moved in a circle through {k} {who}{twice}: {firsts[0]:,.0f} out, {backs[0]:,.0f} back "
                    f"to the first account; {days} days in all",
                    truth="suspicious", event=end.date(), customers=[c["customer_id"] for c, _ in ring],
                    related=[a["account_id"] for _, a in ring] + [c["customer_id"] for c, _ in ring],
                    scenario="unusual_volume", txns=hops)
        return {"tm01": set(), "tm02": set()}

    def _plant_name_variant(self, split: str, kind: str, place: str):
        r = self.r
        exact = {n.lower() for e in self.sanctions for n in [e["full_name"]] + e["aliases"]}
        entries = [e for e in self.sanctions if e["entity_type"] == "individual"]
        e = r.choice(entries)
        name = make_variant(r, e, kind)
        if name is None or name.lower() in exact or name in self._names:
            return None
        day = self._day_in(split, lo_min=2)
        if place == "customer":
            country = e["country"] if e["country"] not in self.hr and r.random() < 0.5 else self.home
            c = self.customer(ctype="individual", onboarded=day, country=country,
                              date_of_birth=e["date_of_birth"] if r.random() < 0.7 else None)
            self._names.add(name)
            c["full_name"] = name
            c["last_sanctions_screen_date"] = max(day, c["last_sanctions_screen_date"])
            a = self.account(c, opened=min(day + timedelta(days=r.randint(0, 5)), self._ago(1)))
            self.activity(c, a)
            self.label3("sanctions_name_variant", "customers", "detect", [c["customer_id"]],
                        f"New customer's name is a {kind.replace('_', ' ')} of a sanctions list entry; screening passed it. "
                        f"Variant type: {kind}.",
                        truth="suspicious", event=day, customers=[c["customer_id"]],
                        related=[c["customer_id"], e["entry_id"]], scenario="name_screening")
        else:
            c, a = self._holder(opened=self._d(1) - timedelta(days=r.randint(30, 900)))
            direction = "out" if r.random() < 0.7 else "in"
            t = self.wire(c, a, self._at(day), direction, r.uniform(1500, 25000), name, self._safe_country(e["country"]))
            self.label3("sanctions_name_variant", "transactions", "detect", [t["transaction_id"]],
                        f"Wire {'to' if direction == 'out' else 'from'} a party whose name is a {kind.replace('_', ' ')} "
                        f"of a sanctions list entry; screening cleared it. Variant type: {kind}.",
                        truth="suspicious", event=day, customers=[c["customer_id"]],
                        related=[t["transaction_id"], e["entry_id"]], scenario="name_screening", txns=[t])
        return {"tm01": set(), "tm02": set()}

    def _plant_structuring(self, split: str):
        r = self.r
        n = r.randint(3, 6)
        last = self._day_in(split, lo_min=10)
        offs = sorted(r.sample(range(0, 6), n))
        first = last - timedelta(days=offs[-1])
        c, a = self._holder(opened=first - timedelta(days=r.randint(60, 2000)))
        deps = [self.txn(c, a, self._at(first + timedelta(days=o), 9, 16), "cash_deposit",
                         r.uniform(self.near_lo + 50, self.near_hi - 50), channel=r.choice(["branch", "atm"])) for o in offs]
        failing = self._tm01_failing(deps)
        self.label3("structuring", "transactions", "fail", failing,
                    f"{n} cash deposits just under the reporting threshold within {offs[-1] + 1} days",
                    policy="TM-01", check="near-threshold-deposits", truth="suspicious", event=last,
                    customers=[c["customer_id"]], related=[d["transaction_id"] for d in deps] + [c["customer_id"]],
                    scenario="large_cash", txns=deps)
        return {"tm01": set(failing), "tm02": set()}

    def _plant_structuring_evasive(self, split: str, kind: str):
        r = self.r
        last = self._day_in(split, lo_min=35)
        if kind == "below_band":
            n, span = r.randint(4, 7), r.randint(7, 14)
            c, a = self._holder(opened=last - timedelta(days=r.randint(90, 2000)))
            days = sorted(r.sample(range(0, span), n - 1)) + [span]
            deps = [self.txn(c, a, self._at(last - timedelta(days=span - d), 9, 16), "cash_deposit",
                             r.uniform(self.near_lo * 0.875, self.near_lo - 10), channel="branch") for d in days]
            desc = f"{n} cash deposits just under the rule's band ({span} days), adding up to {sum(t['amount'] for t in deps):,.0f}"
            custs, records = [c], [c]
        elif kind == "spaced":
            n, gap = r.randint(4, 6), r.randint(4, 6)
            c, a = self._holder(opened=last - timedelta(days=r.randint(90, 2000)))
            deps = [self.txn(c, a, self._at(last - timedelta(days=gap * (n - 1 - i)), 9, 16), "cash_deposit",
                             r.uniform(self.near_lo + 50, self.near_hi - 50), channel="branch") for i in range(n)]
            desc = f"{n} cash deposits just under the threshold, spaced {gap} days apart so no week holds three"
            custs, records = [c], [c]
        else:
            k = r.randint(3, 4)
            col_c, col = self._holder(opened=last - timedelta(days=r.randint(60, 1500)))
            deps, moves, custs = [], [], []
            for _ in range(k):
                dc, da = self._holder(opened=last - timedelta(days=r.randint(60, 1500)))
                day = last - timedelta(days=r.randint(8, 12))
                mine = [self.txn(dc, da, self._at(day + timedelta(days=j), 9, 16), "cash_deposit",
                                 r.uniform(self.near_lo + 50, self.near_hi - 50), channel="branch")
                        for j in range(r.randint(1, 2))]
                deps += mine
                when = max(t["timestamp"] for t in mine) + timedelta(hours=r.randint(50, 80))
                moves.append(self._move(dc, da, col_c, col, when, sum(t["amount"] for t in mine) * r.uniform(0.95, 1.0))[0])
                custs.append(dc)
            got = sum(t["amount"] for t in moves)
            if r.random() < 0.5:
                moves.append(self.wire(col_c, col, max(t["timestamp"] for t in moves) + timedelta(hours=r.randint(50, 120)),
                                       "out", got * r.uniform(0.85, 0.95), self._client_name(), r.choice(self._foreign)))
            custs = [col_c] + custs
            records = custs
            desc = (f"{k} people each paid cash just under the threshold, then moved it to one account "
                    f"({got:,.0f} in all)")
            deps += moves
        end = max(t["timestamp"] for t in deps)
        if end >= self.end or self._split_of(end.date()) != split:
            return None
        self.label3("structuring_evasive", "customers", "detect", [c["customer_id"] for c in records], desc,
                    truth="suspicious", event=end.date(), customers=[c["customer_id"] for c in custs],
                    scenario="large_cash", txns=deps)
        return {"tm01": set(), "tm02": set()}

    def _pass_through_in(self, c, a, when, amount, how):
        if how == "wire_in":
            return self.wire(c, a, when, "in", amount, self._client_name(), self.r.choice(self._foreign))
        if how == "cash_deposit":
            return self.txn(c, a, when, "cash_deposit", amount, channel="branch")
        return self._ext(c, a, when, "transfer_in", amount, name=self._client_name())

    def _pass_through_out(self, c, a, when, amount):
        if self.r.random() < 0.6:
            return self.wire(c, a, when, "out", amount, self._client_name(), self.r.choice(self._foreign))
        return self._ext(c, a, when, "transfer_out", amount, name=self._client_name())

    def _plant_pass_through(self, split: str):
        r = self.r
        day = self._day_in(split, lo_min=62, hi_max=self.days - 2)
        c, a = self._holder(ctype="business" if r.random() < 0.3 else "individual",
                            opened=day - timedelta(days=r.randint(60, 1500)), wires=False)
        how = r.choice(["wire_in", "transfer_in", "cash_deposit"])
        amount = r.uniform(10000, 20000) if how == "cash_deposit" else r.uniform(6000, 25000)
        inflow = self._pass_through_in(c, a, self._at(day, 8, 14), amount, how)
        total, n = amount * r.uniform(0.9, 0.99), r.randint(1, 2)
        outs = [self._pass_through_out(c, a, inflow["timestamp"] + timedelta(hours=r.randint(2, 46)), total / n)
                for _ in range(n)]
        end = max(t["timestamp"] for t in outs)
        if end >= self.end or self._split_of(end.date()) != split:
            return None
        self.label3("pass_through", "accounts", "fail", [a["account_id"]],
                    f"Incoming {how.replace('_', ' ')} of {amount:,.0f} sent straight back out within 48 hours",
                    policy="TM-02", check="inflows-not-passed-through", truth="suspicious", event=end.date(),
                    customers=[c["customer_id"]], related=[a["account_id"], inflow["transaction_id"]] +
                    [t["transaction_id"] for t in outs], scenario="rapid_movement", txns=[inflow] + outs)
        return {"tm01": set(), "tm02": {a["account_id"]}}

    def _plant_pass_through_evasive(self, split: str, kind: str):
        r = self.r
        day = self._day_in(split, lo_min=10, hi_max=55 if kind == "old" else self.days - 5)
        c, a = self._holder(ctype="business" if r.random() < 0.3 else "individual",
                            opened=day - timedelta(days=r.randint(60, 1500)), wires=False)
        how = r.choice(["wire_in", "transfer_in", "cash_deposit"])
        amount = r.uniform(10000, 20000) if how == "cash_deposit" else r.uniform(6000, 25000)
        inflow = self._pass_through_in(c, a, self._at(day, 8, 14), amount, how)
        t0 = inflow["timestamp"]
        if kind == "partial":
            share = r.uniform(0.75, 0.88)
            outs = [self._pass_through_out(c, a, t0 + timedelta(hours=r.randint(2, 40)), amount * share)]
            desc = f"{share:.0%} of an incoming {amount:,.0f} sent straight out: just under the rule's limit"
        elif kind == "slow":
            share, lag = r.uniform(0.9, 0.98), r.randint(50, 96)
            outs = [self._pass_through_out(c, a, t0 + timedelta(hours=lag), amount * share)]
            desc = f"{share:.0%} of an incoming {amount:,.0f} sent out after {lag} hours: just past the rule's window"
        elif kind == "split":
            k = r.randint(3, 5)
            share = r.uniform(0.9, 0.98)
            first = amount * r.uniform(0.3, 0.55)
            outs = [self._pass_through_out(c, a, t0 + timedelta(hours=r.randint(2, 40)), first)]
            rest = amount * share - first
            outs += [self._pass_through_out(c, a, t0 + timedelta(hours=r.randint(50, 120)), rest / (k - 1))
                     for _ in range(k - 1)]
            desc = f"An incoming {amount:,.0f} split across {k} payees over five days ({share:.0%} sent on)"
        else:
            share = r.uniform(0.92, 0.99)
            outs = [self._pass_through_out(c, a, t0 + timedelta(hours=r.randint(2, 30)), amount * share)]
            desc = f"{share:.0%} of an incoming {amount:,.0f} sent straight out, before the rule's 30-day window"
        end = max(t["timestamp"] for t in outs)
        if end >= self.end or self._split_of(end.date()) != split:
            return None
        self.label3("pass_through_evasive", "accounts", "detect", [a["account_id"]], desc + f" (kind: {kind})",
                    truth="suspicious", event=end.date(), customers=[c["customer_id"]],
                    related=[a["account_id"], inflow["transaction_id"]] + [t["transaction_id"] for t in outs],
                    scenario="rapid_movement", txns=[inflow] + outs)
        return {"tm01": set(), "tm02": set()}

    # ------------------------------------------------------------ decoys
    def _plant_payroll(self, split: str):
        r = self.r
        end_target = self._day_in(split, lo_min=40)  # room for at least two paydays
        c, a = self._holder(ctype="business", opened=self._d(1) - timedelta(days=r.randint(365, 3000)))
        staff = [(self._person_cp(), self._iban(self.home), r.uniform(1500, 5000)) for _ in range(r.randint(10, 40))]
        paid = []
        d = end_target
        while d.weekday() != 4:  # last payday is a Friday on or before the target
            d -= timedelta(days=1)
        paydays = [d]
        while paydays[-1] - timedelta(days=28) > self.start + timedelta(days=8):
            p = paydays[-1] - timedelta(days=28)
            paydays.append(p)
        lumps = []
        for p in paydays:
            total = sum(s[2] for s in staff)
            lump_day = p - timedelta(days=r.randint(3, 8))
            lumps.append(self._ext(c, a, self._at(lump_day, 8, 20), "transfer_in", total * r.uniform(1.1, 1.4),
                                   name=self._client_name()))
            for name, acct, pay in staff:
                paid.append(self._ext(c, a, self._at(p, 9, 11), "transfer_out", pay * r.uniform(0.98, 1.02),
                                      name=name, account=acct))
        end = max(t["timestamp"] for t in paid)
        if end >= self.end or self._split_of(end.date()) != split:
            return None
        self.label3("decoy_payroll", "accounts", "clear", [a["account_id"]],
                    f"Business pays {len(staff)} staff on the same Friday every four weeks: legitimate payroll",
                    truth="legitimate", event=end.date(), customers=[c["customer_id"]],
                    scenario="unusual_volume", txns=paid[-len(staff):])
        return {"tm01": set(), "tm02": set()}

    def _plant_family(self, split: str):
        r = self.r
        from .generator import FIRST, LAST
        end = self._day_in(split, lo_min=40)
        surname = r.choice(LAST)
        size = r.randint(3, 5)
        names = [f"{f} {surname}" for f in r.sample(FIRST, size)]
        if any(n in self._names for n in names):
            return None
        hh = self._tmp("H")
        members = []
        for i, name in enumerate(names):
            age = r.randint(40, 70) if i < 2 else r.randint(18, 30)
            c, a = self._holder(opened=self._d(1) - timedelta(days=r.randint(200, 4000)), name=name,
                                date_of_birth=self.as_of - timedelta(days=age * 365 + r.randint(0, 364)))
            c["household_id"] = hh
            sav = self.account(c, product="savings", opened=a["opened_date"]) if r.random() < 0.5 else None
            members.append((c, a, sav))
        moves = []
        rnd = lambda lo, hi, step: round(r.uniform(lo, hi) / step) * step
        day = end - timedelta(days=84)
        while day <= end:  # monthly: allowances to the children, savings to own savings account
            if day >= self.start + timedelta(days=1):
                pc, pa, _ = members[0]
                for cc, ca, _ in members[2:]:
                    moves.append(self._move(pc, pa, cc, ca, self._at(day), rnd(100, 800, 50))[0])
                for cc, ca, sav in members:
                    if sav:
                        moves.append(self._move(cc, ca, cc, sav, self._at(day + timedelta(days=1)), rnd(100, 2000, 50))[0])
            day += timedelta(days=28)
        loop = r.random() < 0.4
        if r.random() < 0.7:  # a loan repaid in instalments
            lender, borrower = members[r.randint(0, 1)], members[r.randint(2, size - 1)]
            amount, k = rnd(2000, 10000, 500), r.randint(2, 4)
            lent = end - timedelta(days=r.randint(30, 70))
            moves.append(self._move(lender[0], lender[1], borrower[0], borrower[1], self._at(lent), amount)[0])
            for j in range(k):
                when = lent + timedelta(days=(j + 1) * r.randint(7, 14))
                if when < end:
                    moves.append(self._move(borrower[0], borrower[1], lender[0], lender[1], self._at(when), amount / k)[0])
        if loop:  # three relatives settle shared costs round the circle
            a1, b1, c1 = r.sample(members, 3)
            t = end - timedelta(days=r.randint(25, 45))
            for (sc, sa, _), (dc, da, _) in ((a1, b1), (b1, c1), (c1, a1)):
                moves.append(self._move(sc, sa, dc, da, self._at(t), rnd(200, 3000, 50))[0])
                t += timedelta(days=r.randint(5, 20))
                if t >= end:
                    break
        pc, pa, _ = members[0]
        cc, ca, _ = members[-1]
        moves.append(self._move(pc, pa, cc, ca, self._at(end), rnd(100, 500, 50))[0])
        self.label3("decoy_family", "customers", "clear", [c["customer_id"] for c, _, _ in members],
                    f"Family of {size} ({surname}) moving money between themselves and their own savings: "
                    f"allowances{', a loan repaid in instalments' if any(m['amount'] >= 2000 for m in moves) else ''}"
                    f"{', and shared costs settled round three of them' if loop else ''}",
                    truth="legitimate", event=end, customers=[c["customer_id"] for c, _, _ in members],
                    scenario="rapid_movement", txns=moves)
        return {"tm01": set(), "tm02": set()}

    def _plant_seasonal(self, split: str, fires: bool):
        r = self.r
        end = self._day_in(split, lo_min=45)
        weeks = r.randint(3, 6)
        c, a = self._holder(ctype="business", opened=self._d(1) - timedelta(days=r.randint(365, 3000)))
        day0 = end - timedelta(days=weeks * 7 - 1)
        deps = []

        def deposit(days, amount):
            when = self._quiet_inflow_time(a, amount, days)
            if when is not None:
                deps.append(self.txn(c, a, when, "cash_deposit", amount, channel="branch"))

        for w in range(weeks):
            for _ in range(r.randint(2, 4)):
                amount = r.uniform(1500, self.near_lo - 100) if r.random() < 0.6 else r.uniform(self.near_hi, 15000)
                deposit([day0 + timedelta(days=w * 7 + r.randint(0, 6))], amount)
        if fires:
            w = r.randint(0, weeks - 1)
            for off in sorted(r.sample(range(0, 6), 3)):
                deposit([day0 + timedelta(days=w * 7 + off)], r.uniform(self.near_lo + 50, self.near_hi - 50))
        else:
            for j in range(r.randint(0, 2)):
                deposit([day0 + timedelta(days=j * 9 + r.randint(0, 1))], r.uniform(self.near_lo + 50, self.near_hi - 50))
        deposit([end], r.uniform(1500, self.near_lo - 100))
        if not deps or max(t["timestamp"] for t in deps).date() != end:
            return None
        failing = self._tm01_failing(deps)
        if fires != bool(failing):
            return None
        desc = (f"Seasonal cash business: {len(deps)} cash deposits over {weeks} weeks of its busy season")
        if fires:
            self.label3("decoy_seasonal_cash", "transactions", "fail", failing,
                        desc + "; three of them in one week fall just under the threshold, so the structuring rule fires",
                        policy="TM-01", check="near-threshold-deposits", truth="legitimate", event=end,
                        customers=[c["customer_id"]], related=[t["transaction_id"] for t in deps] + [c["customer_id"]],
                        scenario="large_cash", txns=deps)
        else:
            self.label3("decoy_seasonal_cash", "customers", "clear", [c["customer_id"]], desc,
                        truth="legitimate", event=end, customers=[c["customer_id"]], scenario="large_cash", txns=deps)
        return {"tm01": set(failing), "tm02": set()}

    def _plant_namesake(self, split: str, used: set[str]):
        r = self.r
        e = r.choice([e for e in self.sanctions if e["entity_type"] == "individual" and e["entry_id"] not in used])
        if e["full_name"] in self._names:
            return None
        day = self._day_in(split, lo_min=2)
        how = r.choices(["dob", "country", "both"], [0.4, 0.3, 0.3])[0]
        dob = e["date_of_birth"]
        if how in ("dob", "both"):
            years = r.randint(3, 40) * (1 if r.random() < 0.5 else -1)
            dob = dob.replace(year=dob.year + years) if dob.year + years <= self.as_of.year - 18 else dob.replace(year=dob.year - abs(years))
        country = self.home if how in ("country", "both") else (e["country"] if e["country"] not in self.hr else self.home)
        if how == "dob" and country == self.home and e["country"] != self.home:
            how = "both"
        c = self.customer(ctype="individual", onboarded=day, country=country, date_of_birth=dob)
        self._names.add(e["full_name"])
        c["full_name"] = e["full_name"]
        c["last_sanctions_screen_date"] = max(day, c["last_sanctions_screen_date"])
        a = self.account(c, opened=min(day + timedelta(days=r.randint(0, 5)), self._ago(1)))
        self.activity(c, a)
        differs = {"dob": "a different date of birth", "country": "a different country",
                   "both": "a different date of birth and country"}[how]
        self.label3("decoy_namesake", "customers", "clear", [c["customer_id"]],
                    f"Genuine namesake: same name as a sanctions list entry but {differs}",
                    truth="legitimate", event=day, customers=[c["customer_id"]],
                    related=[c["customer_id"], e["entry_id"]], scenario="name_screening")
        used.add(e["entry_id"])
        return {"tm01": set(), "tm02": set()}

    def _plant_property_sale(self, split: str):
        r = self.r
        from .generator import LAST
        day = self._day_in(split, lo_min=62, hi_max=self.days - 2)
        c, a = self._holder(opened=day - timedelta(days=r.randint(400, 4000)), wires=False)
        amount = r.uniform(150000, 400000)
        inflow = self._ext(c, a, self._at(day, 9, 12), "transfer_in", amount, name=f"{r.choice(LAST)} & Co Solicitors")
        out = self._ext(c, a, inflow["timestamp"] + timedelta(hours=r.randint(2, 30)), "transfer_out",
                        amount * r.uniform(0.92, 0.99),
                        name=r.choice([f"{r.choice(LAST)} Conveyancing", "Home Mortgage Redemption"]))
        if out["timestamp"] >= self.end or self._split_of(out["timestamp"].date()) != split:
            return None
        self.label3("decoy_property_sale", "accounts", "fail", [a["account_id"]],
                    f"House sale: {amount:,.0f} from the seller's solicitor paid on to the buyer's conveyancer "
                    "the same or next day; legitimate, but the pass-through rule fires",
                    policy="TM-02", check="inflows-not-passed-through", truth="legitimate", event=out["timestamp"].date(),
                    customers=[c["customer_id"]], related=[a["account_id"], inflow["transaction_id"], out["transaction_id"]],
                    scenario="rapid_movement", txns=[inflow, out])
        return {"tm01": set(), "tm02": {a["account_id"]}}

    def _plant_group_collection(self, split: str):
        r = self.r
        from .generator import LAST
        end = self._day_in(split, lo_min=20)
        c, a = self._holder(opened=self._d(1) - timedelta(days=r.randint(200, 3000)))
        k = r.randint(4, 10)
        pay_day = end
        start = pay_day - timedelta(days=r.randint(3, 14))
        ins = [self._ext(c, a, self._at(start - timedelta(days=r.randint(0, 6))), "transfer_in", r.uniform(50, 600))
               for _ in range(k)]
        total = sum(t["amount"] for t in ins)
        out = self._ext(c, a, self._at(pay_day), "transfer_out", total * r.uniform(0.9, 1.0),
                        name=f"{r.choice(LAST)} Travel")
        self.label3("decoy_group_collection", "accounts", "clear", [a["account_id"]],
                    f"Organiser collected {total:,.0f} from {k} friends and paid a travel agent for a group trip",
                    truth="legitimate", event=end, customers=[c["customer_id"]], scenario="unusual_volume",
                    txns=ins + [out])
        return {"tm01": set(), "tm02": set()}

    # ------------------------------------------------------------ alert history
    def alert_history(self, alert, case, by_cust: dict[str, list[dict]], pool: list[dict], label_customers) -> None:
        """About 1,700 alerts from the bank's existing monitoring, decided by analysts.

        Real alerts come from the suspicious patterns; most alerts are on ordinary
        customers and on the decoys. Analysts get about 5% of decisions wrong.
        """
        r = self.r
        made: list[tuple[dict, str, object]] = []

        def raise_for(lb, p_alert: float, max_alerts: int, truth: str):
            custs = label_customers(lb)
            if not custs or r.random() >= p_alert:
                return
            n = r.randint(1, max_alerts)
            chosen = [custs[0]] + [r.choice(custs) for _ in range(n - 1)]  # the same customer can be alerted twice
            for cid in chosen:
                created = min(lb.event_date + timedelta(days=r.randint(1, 10)), self._ago(1))
                scenario = lb.scenario or SUSPICIOUS_SCENARIO.get(lb.typology) or DECOY_SCENARIO.get(lb.typology) or "rapid_movement"
                own = [t for t in lb.txn_ids if t in self._txn_owner and self._txn_owner[t] == cid]
                made.append((alert(created, "pending", None, cust=self._cust_by_id[cid], scenario=scenario,
                                   txs=own[-3:] or None), truth, lb))

        self._txn_owner = {t["transaction_id"]: t["customer_id"] for t in self.txns}
        self._cust_by_id = {c["customer_id"]: c for c in self.customers}
        labels = self.labels + self.labels3
        seen_instances: set[int] = set()
        for lb in labels:
            if lb.ground_truth == "suspicious" and lb.expected_outcome in ("fail", "detect"):
                if lb.policy_id and lb.typology == "mule_ring":
                    continue  # the ring's own label raises its alerts
                raise_for(lb, 0.8, 4, "suspicious")
                seen_instances.add(id(lb))
            elif lb.ground_truth == "legitimate":
                raise_for(lb, 0.75, 3, "legitimate")
        real = sum(1 for _, t, _ in made if t == "suspicious")
        decoy = len(made) - real
        n_background = max(0, round(real / self.alert_real_share) - real - decoy)

        def weight(c):
            tx = by_cust[c["customer_id"]]
            cash = sum(t["type"] == "cash_deposit" for t in tx)
            wires = sum(t["type"] in ("wire_in", "wire_out") for t in tx)
            return 1 + 0.5 * cash + 0.5 * wires + 3 * (c["risk_rating"] == "high") + 2 * (c["customer_type"] == "business")

        weights = [weight(c) for c in pool]
        for c in r.choices(pool, weights, k=n_background):
            tx = by_cust[c["customer_id"]]
            cash = sum(t["type"] == "cash_deposit" for t in tx)
            wires = sum(t["type"] in ("wire_in", "wire_out") for t in tx)
            scenario = r.choices(SCENARIOS, [1 + cash, 0.3 + 2 * (c["risk_rating"] == "high"), 1 + wires,
                                             1 + 2 * (c["customer_type"] == "business"), 0.5])[0]
            created = self._d(r.randint(8, self.days))
            made.append((alert(created, "pending", None, cust=c, scenario=scenario), "legitimate", None))

        # Decisions: about ten stay pending; the rest follow the truth, with analyst error.
        recent = [i for i, (a, _, _) in enumerate(made) if (self.as_of - a["created_date"]).days <= 20]
        pending = set(r.sample(recent, min(self.pending_alerts, len(recent))))
        for i, (a, truth, lb) in enumerate(made):
            right = r.random() >= self.analyst_error
            if i not in pending:
                age = (self.as_of - a["created_date"]).days
                a["decision_date"] = a["created_date"] + timedelta(days=r.randint(0, min(25, age - 1)))
                a["decision"] = (truth if right else {"suspicious": "legitimate", "legitimate": "suspicious"}[truth])
                a["decision"] = "suspicious" if a["decision"] == "suspicious" else "not_suspicious"
                if a["decision"] == "suspicious":
                    waited = (self.as_of - a["decision_date"]).days
                    if waited > 25 or r.random() < 0.5:
                        case(a, r.randint(1, min(25, waited)))
                    else:
                        case(a, None)  # still inside the reporting deadline
            self.alert_truth.append({"alert": a, "truth": truth, "label": lb,
                                     "analyst_correct": None if i in pending else right, "control_test": False})
