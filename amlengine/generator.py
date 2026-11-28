"""Synthetic AML dataset with planted, labelled cases.

How it works
1. Build a clean background population: customers, accounts and 90 days of
   ordinary activity that passes every policy.
2. Plant known problems on fresh customers, one function per policy, and
   record a label for each: which policy and check should catch it, and the
   exact records expected to fail.
3. Plant ML-only patterns (mule ring, circular flow, sanctions name variant)
   that no rule should catch; phase 3 models are measured on these.
4. Phase 3 (generator_ml): many varied suspicious patterns, legitimate
   look-alikes (decoys) and an alert history with analyst decisions.
5. Shuffle and renumber IDs so planted records can't be spotted by their ID.

Every name, account number and sanctions entry is invented.
"""
from __future__ import annotations

import csv
import json
import math
import random
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from .config import DataModel, Phase3Config, Profile
from .dataset import ALERT_TRUTH_COLUMNS, LABEL_COLUMNS
from .generator_ml import Phase3Plants

FIRST = ["Amina", "Ben", "Chen", "Daniela", "Emeka", "Fatima", "George", "Hana", "Ivan", "Jun", "Kwame",
         "Laura", "Mohammed", "Nadia", "Oscar", "Priya", "Quentin", "Rosa", "Samuel", "Tariq", "Uma",
         "Victor", "Wei", "Ximena", "Yusuf", "Zara", "Aisha", "Bruno", "Chloe", "Diego", "Elena", "Femi",
         "Grace", "Hiro", "Ines", "Jamal", "Kemi", "Leon", "Maya", "Noah", "Omar", "Paula", "Rahul", "Sofia",
         "Tomas", "Ugo", "Vera", "Wanjiru", "Yara", "Zeynep", "Adam", "Bianca", "Carlos", "Dina", "Eitan", "Freya",
         "Gabriel", "Helena", "Ikram", "Joao", "Kofi", "Lina", "Marco", "Nora", "Olu", "Pedro", "Rania", "Sven",
         "Thandi", "Valentina"]
LAST = ["Adeyemi", "Brown", "Chowdhury", "Diaz", "Eriksen", "Fischer", "Garcia", "Haddad", "Ibrahim",
        "Johnson", "Kim", "Lopez", "Mensah", "Nakamura", "Okafor", "Patel", "Quinn", "Rossi", "Silva",
        "Tanaka", "Usman", "Varga", "Wang", "Xu", "Yilmaz", "Zhou", "Ahmed", "Becker", "Costa", "Dubois",
        "Evans", "Farouk", "Gomez", "Hughes", "Ivanova", "Jensen", "Khan", "Larsen", "Moreau", "Novak", "Osei",
        "Petrov", "Ramos", "Schmidt", "Torres", "Owusu", "Bianchi", "Castro", "Dimitrov", "Fernandes", "Gupta",
        "Hassan", "Iyer", "Jovanovic", "Kowalski", "Lindqvist", "Mwangi", "Nguyen", "Oliveira", "Pereira", "Reyes",
        "Sato", "Toure", "Vasquez", "Weber", "Yamamoto", "Zimmermann", "Achebe", "Banda", "Cohen"]
BUSINESS = ["Trading", "Logistics", "Foods", "Consulting", "Imports", "Textiles", "Motors", "Pharmacy",
            "Construction", "Electronics", "Farms", "Media"]
MERCHANTS = ["Grocer", "Fuel Station", "Pharmacy", "Restaurant", "Online Store", "Electronics Shop",
             "Bookshop", "Utility Co", "Telecom", "Transit", "Cafe", "Clothing Store"]
STREETS = ["Market Street", "Station Road", "Hill Avenue", "River Lane", "Park Road", "King Street"]
FOREIGN = ["GB", "DE", "FR", "AE", "SG", "NG", "IN", "CN", "BR", "ZA", "KE", "TR", "US", "CA", "MX", "PH"]
SYLLABLES = ["dra", "vek", "ol", "stan", "mir", "zor", "kal", "eth", "vos", "rin", "tor", "gul", "bax",
             "ner", "sha", "quo", "lim", "dez", "yar", "fen", "kov", "ul", "tem", "rax"]
VARIANT_SWAPS = {"k": "c", "c": "k", "v": "w", "i": "y", "y": "i", "e": "a", "o": "u"}

IN_TYPES = {"transfer_in", "cash_deposit", "wire_in"}


@dataclass
class Label:
    typology: str
    policy_id: str | None
    check_id: str | None
    entity: str
    expected_outcome: str  # fail | insufficient_evidence | detect
    record_ids: list[str]
    related_ids: list[str]
    description: str
    ground_truth: str | None = None  # suspicious | legitimate | control_gap (filled in if left out)
    event_date: date | None = None   # when the pattern is complete (filled in if left out)
    customers: list[str] = field(default_factory=list)
    scenario: str | None = None
    txn_ids: list[str] = field(default_factory=list)


class Generator(Phase3Plants):
    def __init__(self, profile: Profile, model: DataModel, seed: int = 42, as_of: date | None = None,
                 n_customers: int = 1200, days: int = 90, home_country: str = "XX", phase3: Phase3Config | None = None):
        self.p, self.model = profile, model
        self.r = random.Random(seed)
        self.seed, self.as_of, self.days = seed, as_of or date.today(), days
        self.start = self.as_of - timedelta(days=days)
        self.end = datetime.combine(self.as_of, datetime.min.time())  # activity stops before as_of
        self.n_customers, self.home = n_customers, home_country

        lk = profile.lookup
        self.cur = profile.currency
        self.hr = list(lk("$profile.high_risk_jurisdictions"))
        self.kyc = lk("$profile.kyc_refresh_months")
        self.rescreen = lk("$profile.customer_rescreen_days")
        self.cdd_thr = lk("$profile.cdd_occasional_threshold")
        self.wire_thr = lk("$profile.wire_full_info_threshold")
        self.sla = lk("$profile.alert_review_sla_days")
        self.str_days = lk("$profile.str_reporting_deadline_days")
        self.retention = lk("$profile.record_retention_years")
        s = lk("$profile.structuring")
        self.near_lo = s["band_low_pct"] * s["reference_threshold"]
        self.near_hi = s["reference_threshold"]
        self.struct_window, self.struct_max = s["window_days"], s["max_near_threshold_count"]
        pt = lk("$profile.pass_through")
        self.pt_hours, self.pt_min_single, self.pt_ratio = pt["window_hours"], pt["min_single_inflow"], pt["max_out_ratio"]
        self.pt_min_30d = pt["min_inflow_30d"]

        self.customers: list[dict] = []
        self.accounts: list[dict] = []
        self.txns: list[dict] = []
        self.alerts: list[dict] = []
        self.cases: list[dict] = []
        self.sanctions: list[dict] = []
        self.stores: list[dict] = []
        self.labels: list[Label] = []
        self.labels3: list[Label] = []      # phase 3 labels, numbered after the original ones
        self.alert_truth: list[dict] = []
        self.plant_customers: set[str] = set()
        self.background_customers: set[str] = set()
        self._seq = 0
        self._names: set[str] = set()
        self.phase3 = phase3 or Phase3Config.load()
        self.alert_real_share, self.analyst_error, self.pending_alerts = 0.14, 0.05, 10

    # ------------------------------------------------------------ helpers
    def _tmp(self, kind: str) -> str:
        self._seq += 1
        return f"~{kind}{self._seq}"

    def _ago(self, days: int) -> date:
        return self.as_of - timedelta(days=days)

    def _at(self, d: date, lo: int = 8, hi: int = 20) -> datetime:
        r = self.r
        return datetime(d.year, d.month, d.day, r.randint(lo, hi), r.randint(0, 59), r.randint(0, 59))

    def _person(self) -> str:
        for _ in range(1000):
            n = f"{self.r.choice(FIRST)} {self.r.choice(LAST)}"
            if n not in self._names:
                self._names.add(n)
                return n
        raise RuntimeError("ran out of unique names")

    def _company(self) -> str:
        for _ in range(1000):
            n = f"{self.r.choice(LAST)} {self.r.choice(BUSINESS)} Ltd"
            if n not in self._names:
                self._names.add(n)
                return n
        raise RuntimeError("ran out of unique company names")

    def _iban(self, country: str) -> str:
        return f"{country}{self.r.randint(10, 99)}{self.r.randint(10**11, 10**12 - 1)}"

    def _address(self, country: str) -> str:
        return f"{self.r.randint(1, 250)} {self.r.choice(STREETS)}, {country}"

    def _invented(self, parts: int) -> str:
        return "".join(self.r.choice(SYLLABLES) for _ in range(parts)).capitalize()

    @staticmethod
    def _variant(name: str) -> str:
        """One-letter spelling variant of the first word (e.g. Dravek Olstan -> Drawek Olstan)."""
        first, *rest = name.split(" ")
        for i, ch in enumerate(first):
            if i > 0 and ch in VARIANT_SWAPS:
                return " ".join([first[:i] + VARIANT_SWAPS[ch] + first[i + 1:]] + rest)
        return " ".join([first + "a"] + rest)

    # ------------------------------------------------------------ pass-through safety
    def _account_txns(self, acct: dict) -> list[dict]:
        return [t for t in self.txns if t["account_id"] == acct["account_id"]]

    def _max_ratio(self, txns: list[dict], since: datetime | None = None) -> float:
        """Pass-through ratio exactly as the data model defines it (completed payments only)."""
        window = timedelta(hours=self.pt_hours)
        done = [t for t in txns if t["status"] == "completed"]
        best = 0.0
        for inf in done:
            if inf["direction"] != "in" or inf["amount"] < self.pt_min_single:
                continue
            if since is not None and inf["timestamp"] < since:
                continue
            out = sum(t["amount"] for t in done if t["direction"] == "out"
                      and inf["timestamp"] < t["timestamp"] <= inf["timestamp"] + window)
            best = max(best, out / inf["amount"])
        return best

    def _safe_time(self, acct: dict, direction: str, amount: float, lo_days: int, hi_days: int) -> datetime:
        """A time for a planted payment that can't create an accidental pass-through flag."""
        existing = self._account_txns(acct)
        for _ in range(500):
            when = self._at(self._ago(self.r.randint(lo_days, hi_days)))
            if when.date() <= acct["opened_date"]:
                continue
            probe = existing + [{"timestamp": when, "direction": direction, "amount": amount, "status": "completed"}]
            if self._max_ratio(probe) <= 0.7:
                return when
        raise RuntimeError("no quiet time found for a planted payment")

    def label(self, typology, policy_id, check_id, entity, outcome, record_ids, description, related=None, **extra):
        self.labels.append(Label(typology, policy_id, check_id, entity, outcome, list(record_ids),
                                 list(related or record_ids), description, **extra))

    # ------------------------------------------------------------ factories
    def customer(self, *, rel="account_holder", ctype=None, country=None, onboarded=None, risk="auto",
                 pep=False, **override) -> dict:
        r = self.r
        ctype = ctype or ("business" if r.random() < 0.12 else "individual")
        country = country or (self.home if r.random() < 0.92 else r.choice(FOREIGN))
        onboarded = onboarded or self._ago(r.randint(120, 3650))
        if risk == "auto":
            if pep or country in self.hr:
                risk = "high"
            else:
                risk = r.choices(["low", "medium", "high"], [0.62, 0.30, 0.08])[0]
        c = {
            "customer_id": self._tmp("C"),
            "full_name": self._company() if ctype == "business" else self._person(),
            "customer_type": ctype, "relationship_type": rel, "country": country,
            "onboarded_date": onboarded, "status": "active",
            "id_verified_date": onboarded, "risk_rating": risk, "risk_rated_date": onboarded if risk else None,
            "is_pep": pep, "edd_completed_date": onboarded if risk == "high" else None,
            "senior_approval_date": onboarded if pep else None, "last_kyc_review_date": None,
            "last_sanctions_screen_date": self._ago(r.randint(0, self.rescreen - 1)),
            "date_of_birth": self.as_of - timedelta(days=r.randint(18 * 365, 85 * 365)) if ctype == "individual" else None,
            "household_id": None,
        }
        if rel == "account_holder":
            cycle_days = self.kyc[risk or "medium"] * 28  # 28 days per month: always inside the cycle
            c["last_kyc_review_date"] = max(onboarded, self._ago(r.randint(0, cycle_days)))
        elif r.random() < 0.5:
            c["id_verified_date"] = None  # walk-in customer who never needed full CDD
        c.update(override)
        self.customers.append(c)
        return c

    def account(self, cust: dict, product=None, opened=None, status="active", closed=None) -> dict:
        if product is None:
            product = "business_current" if cust["customer_type"] == "business" else "current"
        if opened is None:
            opened = min(cust["onboarded_date"] + timedelta(days=self.r.randint(0, 20)), self._ago(1))
        a = {"account_id": self._tmp("A"), "customer_id": cust["customer_id"], "product": product,
             "opened_date": opened, "status": status, "closed_date": closed}
        self.accounts.append(a)
        return a

    def txn(self, cust, acct, when: datetime, ttype: str, amount: float, **kw) -> dict:
        channel = {"card_payment": "card", "cash_deposit": "branch", "cash_withdrawal": "atm",
                   "transfer_in": "online", "transfer_out": "online"}.get(ttype, "online")
        t = {"transaction_id": self._tmp("T"), "timestamp": when, "customer_id": cust["customer_id"],
             "account_id": acct["account_id"] if acct else None, "type": ttype,
             "direction": "in" if ttype in IN_TYPES else "out", "amount": round(amount, 2),
             "currency": self.cur, "channel": channel, "counterparty_name": None, "counterparty_account": None,
             "counterparty_country": None, "cross_border": False, "originator_name": None,
             "originator_account": None, "originator_address_or_id": None, "beneficiary_name": None,
             "beneficiary_account": None, "screening_status": "not_applicable", "status": "completed"}
        t.update(kw)
        self.txns.append(t)
        return t

    def wire(self, cust, acct, when, direction, amount, cp_name, cp_country, *, cp_account=None,
             screening="clear", status="completed", omit=()) -> dict:
        cross = cp_country != self.home
        cp_account = cp_account or self._iban(cp_country)
        own = (cust["full_name"], acct["account_id"], self._address(self.home))
        other = (cp_name, cp_account, self._address(cp_country))
        orig, benef = (own, other) if direction == "out" else (other, own)
        fields = {"counterparty_name": cp_name, "counterparty_account": cp_account,
                  "counterparty_country": cp_country, "cross_border": cross,
                  "originator_name": orig[0], "originator_account": orig[1], "originator_address_or_id": orig[2],
                  "beneficiary_name": benef[0], "beneficiary_account": benef[1],
                  "screening_status": screening, "status": status, "channel": "swift" if cross else "online"}
        for f in omit:
            fields[f] = None
        return self.txn(cust, acct, when, "wire_out" if direction == "out" else "wire_in", amount, **fields)

    # ------------------------------------------------------------ background activity
    def activity(self, cust: dict, acct: dict, *, wires=True, near_threshold=False) -> None:
        """Ordinary activity for one account that passes every policy."""
        r = self.r
        lo = max(self.start, acct["opened_date"] + timedelta(days=1))
        hi = acct["closed_date"] or self.as_of
        if lo >= hi:
            return
        biz = cust["customer_type"] == "business"
        income = r.uniform(8000, 40000) if biz else min(max(r.lognormvariate(math.log(3500), 0.45), 1200), 12000)
        card_cap = 600 if biz else 400
        mine: list[dict] = []
        pay_day = r.randint(1, 28)
        d = lo
        while d < hi:
            if not biz and d.day == pay_day:
                mine.append(self.txn(cust, acct, self._at(d, 6, 9), "transfer_in", income,
                                     counterparty_name=f"{r.choice(LAST)} {r.choice(BUSINESS)} Ltd",
                                     counterparty_country=self.home))
                rent_day = d + timedelta(days=r.randint(5, 10))
                if rent_day < hi:
                    mine.append(self.txn(cust, acct, self._at(rent_day), "transfer_out", income * r.uniform(0.25, 0.35),
                                         counterparty_name="Landlord " + r.choice(LAST), counterparty_country=self.home))
            if biz and d.weekday() == 0:
                inflow = income / 4 * r.uniform(0.7, 1.3)
                mine.append(self.txn(cust, acct, self._at(d), "transfer_in", inflow,
                                     counterparty_name=self._client_name(), counterparty_country=self.home))
                pay = d + timedelta(days=r.randint(3, 5))
                if pay < hi:
                    mine.append(self.txn(cust, acct, self._at(pay), "transfer_out", inflow * r.uniform(0.4, 0.6),
                                         counterparty_name=f"{r.choice(LAST)} Supplies", counterparty_country=self.home))
            if r.random() < (0.3 if biz else 0.55):
                amt = min(r.lognormvariate(math.log(income * 0.5 / (60 if biz else 16)), 0.6), card_cap)
                mine.append(self.txn(cust, acct, self._at(d, 8, 22), "card_payment", max(amt, 2),
                                     counterparty_name=r.choice(MERCHANTS), counterparty_country=self.home))
            if r.random() < 0.04:
                mine.append(self.txn(cust, acct, self._at(d), "cash_withdrawal", r.uniform(40, 400)))
            if not biz and r.random() < 0.03:
                mine.append(self.txn(cust, acct, self._at(d), "transfer_in", r.uniform(20, 900),
                                     counterparty_name=self._person_cp(), counterparty_country=self.home))
            if r.random() < 0.02:
                mine.append(self.txn(cust, acct, self._at(d, 9, 16), "cash_deposit",
                                     r.uniform(500, 6000) if biz else r.uniform(100, 2000)))
            d += timedelta(days=1)

        if near_threshold:
            nd = lo + timedelta(days=r.randint(0, max((hi - lo).days - 1, 0)))
            mine.append(self.txn(cust, acct, self._at(nd, 9, 16), "cash_deposit", r.uniform(self.near_lo, self.near_hi - 1)))

        if wires and r.random() < (0.3 if biz else 0.1):
            for _ in range(r.randint(1, 4)):
                wd = lo + timedelta(days=r.randint(0, max((hi - lo).days - 1, 0)))
                cp_country = r.choice(FOREIGN) if r.random() < 0.8 else self.home
                amount = r.uniform(1000, 20000) if biz else r.uniform(300, 6000)
                small_foreign = cp_country != self.home and amount < self.wire_thr
                omit = ("originator_address_or_id",) if small_foreign and r.random() < 0.3 else ()
                screening = "false_positive_cleared" if r.random() < 0.06 else "clear"
                direction = "out" if r.random() < 0.6 else "in"
                mine.append(self.wire(cust, acct, self._at(wd), direction, amount, self._client_name(),
                                      cp_country, screening=screening, omit=omit))
        self._fix_pass_through(mine, hi)

    def _client_name(self) -> str:
        return f"{self.r.choice(LAST)} {self.r.choice(BUSINESS)} Co"

    def _person_cp(self) -> str:
        return f"{self.r.choice(FIRST)} {self.r.choice(LAST)}"

    def _fix_pass_through(self, mine: list[dict], hi: date) -> None:
        """Keep background clear of the pass-through red flag (well under the profile ratio)."""
        limit = datetime.combine(hi, datetime.min.time())
        window = timedelta(hours=self.pt_hours)
        for _ in range(200):
            offender = None
            for inf in (t for t in mine if t["direction"] == "in" and t["amount"] >= self.pt_min_single):
                outs = [t for t in mine if t["direction"] == "out" and inf["timestamp"] < t["timestamp"] <= inf["timestamp"] + window]
                if sum(t["amount"] for t in outs) > 0.7 * inf["amount"]:
                    offender = max(outs, key=lambda t: (t["type"] in ("transfer_out", "wire_out"), t["amount"]))
                    break
            if offender is None:
                return
            offender["timestamp"] += timedelta(days=3)
            if offender["timestamp"] >= limit:
                mine.remove(offender)
                self.txns.remove(offender)
        raise RuntimeError("could not clear background pass-through")

    # ------------------------------------------------------------ build
    def build(self) -> "Generator":
        self._sanctions_list()
        self._background()
        self._plant_cdd01()
        self._plant_cdd02()
        self._plant_cdd03()
        self._plant_cdd04()
        self._plant_pep01()
        self._plant_hrc01()
        self._plant_san01()
        self._plant_wir01()
        self._plant_tm01()
        self._plant_tm02()
        self._plant_ml_patterns()
        self.plant_phase3()
        self._resolve_labels()
        self._alerts_and_cases()
        self._record_stores()
        self._resolve_labels()
        self._verify()
        self._finalise_ids()
        return self

    def _verify(self) -> None:
        """Refuse to produce a dataset whose behaviour-based labels aren't exact.

        Field-level policies are controlled directly when records are made; the three
        policies that depend on patterns across transactions are recomputed here.
        """
        expected: dict[tuple, set[str]] = {}
        for lb in self.labels + self.labels3:
            if lb.expected_outcome == "fail":
                expected.setdefault((lb.policy_id, lb.check_id), set()).update(lb.record_ids)

        def compare(key: tuple, found: set[str]) -> None:
            want = expected.get(key, set())
            if found != want:
                raise RuntimeError(f"{key[0]} labels don't match the data: unexpected {sorted(found - want)[:5]}, "
                                   f"missing {sorted(want - found)[:5]}")

        by_acct: dict[str, list[dict]] = {}
        by_cust: dict[str, list[dict]] = {}
        for t in self.txns:
            by_cust.setdefault(t["customer_id"], []).append(t)
            if t["account_id"]:
                by_acct.setdefault(t["account_id"], []).append(t)

        since = self.end - timedelta(days=30)
        found = set()
        for a in self.accounts:
            tx = by_acct.get(a["account_id"], [])
            inflow = sum(t["amount"] for t in tx if t["direction"] == "in" and t["status"] == "completed"
                         and t["timestamp"] >= since)
            if a["status"] != "closed" and inflow >= self.pt_min_30d and self._max_ratio(tx, since) >= self.pt_ratio:
                found.add(a["account_id"])
        compare(("TM-02", "inflows-not-passed-through"), found)

        window = timedelta(days=self.struct_window)
        found = set()
        for tx in by_cust.values():
            near = sorted((t for t in tx if t["type"] == "cash_deposit" and self.near_lo <= t["amount"] < self.near_hi),
                          key=lambda t: t["timestamp"])
            for i, d in enumerate(near):
                if sum(1 for e in near[: i + 1] if d["timestamp"] - e["timestamp"] < window) > self.struct_max:
                    found.add(d["transaction_id"])
        compare(("TM-01", "near-threshold-deposits"), found)

        found = set()
        cust = {c["customer_id"]: c for c in self.customers}
        for cid, tx in by_cust.items():
            c = cust[cid]
            if c["relationship_type"] != "occasional":
                continue
            tx = sorted(tx, key=lambda t: t["timestamp"])
            for d in tx:
                total = sum(e["amount"] for e in tx if d["timestamp"] - timedelta(hours=24) < e["timestamp"] <= d["timestamp"])
                verified = c["id_verified_date"] is not None and c["id_verified_date"] <= d["timestamp"].date()
                if total >= self.cdd_thr and not verified:
                    found.add(d["transaction_id"])
        compare(("CDD-03", "occasional-over-threshold-verified"), found)

    def _sanctions_list(self) -> None:
        names: set[str] = set()
        while len(self.sanctions) < 30:
            individual = len(self.sanctions) < 22
            name = (f"{self._invented(2)} {self._invented(2)}" if individual
                    else f"{self._invented(3)} {self.r.choice(['Holdings', 'Shipping', 'Minerals', 'Group'])}")
            if name in names:
                continue
            names.add(name)
            aliases = [" ".join(reversed(name.split(" ")))] if individual and self.r.random() < 0.5 else []
            self.sanctions.append({"entry_id": self._tmp("S"), "list_name": "SYNTHETIC-UN", "full_name": name,
                                   "aliases": aliases, "entity_type": "individual" if individual else "entity",
                                   "country": self.r.choice(FOREIGN + self.hr),
                                   "listed_date": self._ago(self.r.randint(30, 3000))})

    def _background(self) -> None:
        r = self.r
        holders = []
        for _ in range(self.n_customers):
            occasional = r.random() < 0.04
            c = self.customer(rel="occasional" if occasional else "account_holder", pep=r.random() < 0.008)
            if occasional:
                self._occasional_activity(c)
                continue
            holders.append(c)
            self.background_customers.add(c["customer_id"])
            exited = r.random() < 0.03
            near = c["customer_type"] == "individual" and r.random() < 0.04
            for i in range(1 if r.random() < 0.75 else 2):
                product = None if i == 0 else "savings"
                a = self.account(c, product=product)
                if exited:
                    a["status"] = "closed"
                    a["closed_date"] = max(a["opened_date"] + timedelta(days=30), self._ago(r.randint(5, 200)))
                    if a["closed_date"] >= self.as_of:
                        a["closed_date"] = self._ago(1)
                elif r.random() < 0.04:
                    a["status"] = "dormant"
                    continue  # dormant: no activity in the period
                self.activity(c, a, near_threshold=near and i == 0)
            if exited:
                c["status"] = "exited"
                c["last_sanctions_screen_date"] = self._ago(r.randint(30, 300))

        # Households the bank knows about (joint accounts, shared address).
        people = [c for c in holders if c["customer_type"] == "individual"]
        r.shuffle(people)
        i = 0
        while i < int(len(people) * 0.12):
            size = r.randint(2, 3)
            hh = self._tmp("H")
            for c in people[i:i + size]:
                c["household_id"] = hh
            i += size
        # Customers based in high-risk countries, with enhanced due diligence done.
        for _ in range(2):
            c = self.customer(country=r.choice(self.hr), ctype="individual")
            self.activity(c, self.account(c), wires=False)
        # A few high-risk customers with EDD who send money to a high-risk country.
        senders = [c for c in holders if c["risk_rating"] == "high" and c["status"] == "active"][:3]
        for c in senders:
            acct = next((a for a in self.accounts if a["customer_id"] == c["customer_id"] and a["status"] == "active"), None)
            if acct is None:
                continue
            for _ in range(r.randint(1, 2)):
                amount = r.uniform(1000, 3000)
                when = self._safe_time(acct, "out", amount, 2, min(80, (self.as_of - acct["opened_date"]).days - 1))
                self.wire(c, acct, when, "out", amount, self._person_cp(), self.hr[-1])
        # The screening control working as intended: a true match blocked.
        c = self.customer(ctype="business")
        a = self.account(c)
        self.activity(c, a, wires=False)
        target = self.sanctions[22]  # an entity entry
        self.wire(c, a, self._at(self._ago(r.randint(10, 60))), "out", r.uniform(3000, 9000),
                  target["full_name"], r.choice(FOREIGN), screening="true_match_blocked", status="blocked")

    def _occasional_activity(self, c: dict) -> None:
        r = self.r
        c["onboarded_date"] = self._ago(r.randint(1, self.days - 1))
        if c["id_verified_date"] is not None:
            c["id_verified_date"] = c["onboarded_date"]
        c["risk_rated_date"] = c["onboarded_date"]
        if c["edd_completed_date"]:
            c["edd_completed_date"] = c["onboarded_date"]
        if c["senior_approval_date"]:
            c["senior_approval_date"] = c["onboarded_date"]
        days = sorted(r.sample(range(0, (self.as_of - c["onboarded_date"]).days), k=min(r.randint(1, 4), (self.as_of - c["onboarded_date"]).days)))
        for off in days:
            self.txn(c, None, self._at(c["onboarded_date"] + timedelta(days=off)), "transfer_out", r.uniform(100, 3000),
                     channel="branch", counterparty_name=self._person_cp(), counterparty_country=self.home)

    def _new_holder(self, **kw) -> tuple[dict, dict]:
        c = self.customer(**kw)
        a = self.account(c)
        return c, a

    # ------------------------------------------------------------ planted control failures
    def _plant_cdd01(self) -> None:
        for never in (False, False, True):
            c, a = self._new_holder(onboarded=self._ago(self.r.randint(100, 400)))
            if never:
                c["id_verified_date"] = None
                desc = "Account active but the customer's identity was never verified"
            else:
                c["id_verified_date"] = a["opened_date"] + timedelta(days=self.r.randint(5, 20))
                desc = "Account opened days before the customer's identity was verified"
            self.activity(c, a)
            self.label("account_before_id_verification", "CDD-01", "verified-before-activation", "accounts",
                       "fail", [a["account_id"]], desc, related=[a["account_id"], c["customer_id"]])

    def _plant_cdd02(self) -> None:
        for _ in range(3):
            c, a = self._new_holder(risk=None)
            self.activity(c, a)
            self.label("missing_risk_rating", "CDD-02", "risk-rating-assigned", "customers", "fail",
                       [c["customer_id"]], "Active customer with no risk rating")
            self.label("missing_risk_rating", "CDD-04", "kyc-review-current", "customers", "insufficient_evidence",
                       [c["customer_id"]], "KYC refresh cycle can't be judged without a risk rating")

    def _plant_cdd03(self) -> None:
        for _ in range(2):
            day = self._ago(self.r.randint(5, 60))
            c = self.customer(rel="occasional", onboarded=day, id_verified_date=None, risk="low")
            first = self.txn(c, None, datetime(day.year, day.month, day.day, 10, self.r.randint(0, 59)), "transfer_out",
                             self.r.uniform(7500, 7900), channel="branch", counterparty_name=self._person_cp(),
                             counterparty_country=self.home)
            second = self.txn(c, None, datetime(day.year, day.month, day.day, 15, self.r.randint(0, 59)), "transfer_out",
                              self.r.uniform(7600, 7900), channel="branch", counterparty_name=self._person_cp(),
                              counterparty_country=self.home)
            assert first["amount"] + second["amount"] >= self.cdd_thr
            self.label("linked_occasional_over_threshold", "CDD-03", "occasional-over-threshold-verified",
                       "transactions", "fail", [second["transaction_id"]],
                       "Walk-in customer sent two linked transfers totalling over the threshold the same day, unverified",
                       related=[first["transaction_id"], second["transaction_id"], c["customer_id"]])

    def _plant_cdd04(self) -> None:
        for risk in ("high", "high", "medium", "medium", "low"):
            last = self._ago(self.kyc[risk] * 31 + self.r.randint(30, 120))
            c, a = self._new_holder(risk=risk, onboarded=last - timedelta(days=self.r.randint(30, 500)))
            c["last_kyc_review_date"] = last
            self.activity(c, a)
            self.label("kyc_refresh_overdue", "CDD-04", "kyc-review-current", "customers", "fail",
                       [c["customer_id"]], f"{risk.capitalize()}-risk customer's KYC review is past its "
                                           f"{self.kyc[risk]}-month cycle")

    def _plant_pep01(self) -> None:
        for missing in ("senior_approval_date", "edd_completed_date"):
            c, a = self._new_holder(pep=True, ctype="individual")
            c[missing] = None
            self.activity(c, a)
            what = "senior management approval" if missing == "senior_approval_date" else "enhanced due diligence"
            self.label("pep_controls_missing", "PEP-01", "pep-approved-and-edd", "customers", "fail",
                       [c["customer_id"]], f"Politically exposed person without {what}")

    def _plant_hrc01(self) -> None:
        r = self.r
        c, a = self._new_holder(country=self.hr[0], ctype="individual")
        c["edd_completed_date"] = None
        self.activity(c, a, wires=False)
        self.label("high_risk_country_no_edd", "HRC-01", "high-risk-country-customers", "customers", "fail",
                   [c["customer_id"]], "Customer based in a FATF high-risk jurisdiction without enhanced due diligence")

        c, a = self._new_holder(risk="medium", ctype="individual")
        self.activity(c, a, wires=False)
        amount = r.uniform(1500, 4000)
        t = self.wire(c, a, self._safe_time(a, "out", amount, 10, 60), "out", amount, self._person_cp(), self.hr[-1])
        self.label("high_risk_country_txn_no_edd", "HRC-01", "high-risk-country-transactions", "transactions",
                   "fail", [t["transaction_id"]], "Wire to a high-risk jurisdiction by a customer with no enhanced due diligence",
                   related=[t["transaction_id"], c["customer_id"]])

        c, a = self._new_holder(risk="high", ctype="individual")
        self.activity(c, a, wires=False)
        amount = r.uniform(1500, 4000)
        when = self._safe_time(a, "out", amount, 30, 60)
        t = self.wire(c, a, when, "out", amount, self._person_cp(), self.hr[-1])
        c["edd_completed_date"] = when.date() + timedelta(days=r.randint(5, 20))
        self.label("high_risk_country_txn_before_edd", "HRC-01", "high-risk-country-transactions", "transactions",
                   "fail", [t["transaction_id"]], "Wire to a high-risk jurisdiction sent before enhanced due diligence was completed",
                   related=[t["transaction_id"], c["customer_id"]])

    def _plant_san01(self) -> None:
        r = self.r
        for _ in range(4):
            c, a = self._new_holder()
            c["last_sanctions_screen_date"] = self._ago(r.randint(20, 90))
            self.activity(c, a)
            self.label("customer_not_rescreened", "SAN-01", "customers-rescreened", "customers", "fail",
                       [c["customer_id"]], "Active customer not re-screened within the re-screening period")
        for _ in range(2):
            c, a = self._new_holder()
            self.activity(c, a, wires=False)
            direction, amount = r.choice(["in", "out"]), r.uniform(1500, 12000)
            t = self.wire(c, a, self._safe_time(a, direction, amount, 5, 80), direction, amount,
                          self._client_name(), r.choice(FOREIGN), screening="not_screened")
            self.label("wire_not_screened", "SAN-01", "wires-screened", "transactions", "fail",
                       [t["transaction_id"]], "Wire processed without sanctions screening")
        c, a = self._new_holder(ctype="business")
        self.activity(c, a, wires=False)
        target = self.sanctions[23]
        amount = r.uniform(4000, 15000)
        t = self.wire(c, a, self._safe_time(a, "out", amount, 5, 80), "out", amount,
                      self._variant(target["full_name"]), r.choice(FOREIGN), screening="potential_match_pending")
        self.label("potential_match_released", "SAN-01", "wires-screened", "transactions", "fail",
                   [t["transaction_id"]], "Wire released while a potential sanctions match was still unresolved",
                   related=[t["transaction_id"], target["entry_id"]])

    def _plant_wir01(self) -> None:
        r = self.r
        for missing, direction in (("originator_address_or_id", "out"), ("originator_address_or_id", "in"),
                                   ("beneficiary_account", "out"), ("originator_name", "in")):
            c, a = self._new_holder()
            self.activity(c, a, wires=False)
            amount = r.uniform(1200, 15000)
            t = self.wire(c, a, self._safe_time(a, direction, amount, 5, 85), direction, amount,
                          self._client_name(), r.choice(FOREIGN), omit=(missing,))
            self.label("incomplete_wire_information", "WIR-01", "full-wire-information", "transactions", "fail",
                       [t["transaction_id"]], f"Cross-border wire over the threshold missing {missing.replace('_', ' ')}")

    # ------------------------------------------------------------ planted red flags
    def _plant_tm01(self) -> None:
        r = self.r
        for _ in range(2):
            c, a = self._new_holder(ctype="individual")
            self.activity(c, a)
            base = self._ago(r.randint(15, 60))
            deposits = [self.txn(c, a, self._at(base + timedelta(days=off), 9, 16), "cash_deposit",
                                 r.uniform(self.near_lo + 100, self.near_hi - 100)) for off in (0, 1, 3, 5)]
            # Count within the window, inclusive, exactly as the policy defines it.
            failing = []
            for i, d in enumerate(deposits):
                n = sum(1 for e in deposits[: i + 1] if d["timestamp"] - e["timestamp"] < timedelta(days=self.struct_window))
                if n > self.struct_max:
                    failing.append(d["transaction_id"])
            self.label("structuring", "TM-01", "near-threshold-deposits", "transactions", "fail", failing,
                       "Four cash deposits just under the reporting threshold within six days",
                       related=[d["transaction_id"] for d in deposits] + [c["customer_id"]])

    def _plant_tm02(self) -> None:
        r = self.r
        for _ in range(2):
            c, a = self._new_holder(ctype="individual")
            self.activity(c, a, wires=False)
            when = self._at(self._ago(r.randint(3, 25)), 8, 12)
            amount = r.uniform(12000, 18000)
            inflow = self.wire(c, a, when, "in", amount, self._client_name(), "AE")
            out = self.wire(c, a, when + timedelta(hours=r.randint(6, 30)), "out", amount * r.uniform(0.95, 0.98),
                            self._client_name(), r.choice(["SG", "TR", "CN"]))
            self.label("pass_through", "TM-02", "inflows-not-passed-through", "accounts", "fail", [a["account_id"]],
                       "Large incoming wire sent straight back out abroad within 48 hours",
                       related=[a["account_id"], inflow["transaction_id"], out["transaction_id"]])

    def _plant_ml_patterns(self) -> None:
        """Patterns no single rule catches; phase 3 models are measured on these."""
        r = self.r
        # Mule ring: five fresh accounts each forward one payment to a hub, which later wires it abroad.
        hub_c, hub = self._new_holder(ctype="individual", onboarded=self._ago(r.randint(35, 45)), risk="low")
        mules, total, last = [], 0.0, None
        for i in range(5):
            mc, ma = self._new_holder(ctype="individual", onboarded=self._ago(r.randint(30, 40)), risk="low")
            day = self._ago(20 - i)
            amt = r.uniform(2000, 2900)
            t_in = self.txn(mc, ma, self._at(day, 9, 11), "transfer_in", amt, counterparty_name=self._person_cp(),
                            counterparty_country=self.home)
            fwd = amt * r.uniform(0.96, 0.99)
            when = t_in["timestamp"] + timedelta(hours=r.randint(2, 20))
            self.txn(mc, ma, when, "transfer_out", fwd, counterparty_name=hub_c["full_name"],
                     counterparty_account=hub["account_id"], counterparty_country=self.home)
            self.txn(hub_c, hub, when, "transfer_in", fwd, counterparty_name=mc["full_name"],
                     counterparty_account=ma["account_id"], counterparty_country=self.home)
            mules.append(ma["account_id"])
            total += fwd
            last = when
        self.wire(hub_c, hub, last + timedelta(days=4), "out", total * 0.95, self._client_name(), "AE")
        self.label("mule_ring", None, None, "accounts", "detect", [hub["account_id"]] + mules,
                   "Five new accounts each forward one payment to a hub account, which wires the total abroad four days later",
                   event_date=(last + timedelta(days=4)).date())

        # Circular flow between three businesses.
        ring = [self._new_holder(ctype="business", risk="low") for _ in range(3)]
        start, amt = self._ago(r.randint(12, 20)), r.uniform(5500, 7000)
        for i in range(3):
            (sc, sa), (dc, da) = ring[i], ring[(i + 1) % 3]
            when = self._at(start + timedelta(days=3 * i))
            amt *= r.uniform(0.97, 0.99)
            self.txn(sc, sa, when, "transfer_out", amt, counterparty_name=dc["full_name"],
                     counterparty_account=da["account_id"], counterparty_country=self.home)
            self.txn(dc, da, when, "transfer_in", amt, counterparty_name=sc["full_name"],
                     counterparty_account=sa["account_id"], counterparty_country=self.home)
        self.label("circular_flow", None, None, "accounts", "detect", [a["account_id"] for _, a in ring],
                   "Money moves in a circle between three businesses, three days apart", event_date=when.date())

        # Customer whose name is a spelling variant of a sanctioned person; screening said "clear".
        target = self.sanctions[0]
        c, a = self._new_holder(ctype="individual")
        self._names.add(self._variant(target["full_name"]))
        c["full_name"] = self._variant(target["full_name"])
        c["date_of_birth"] = None  # this is the listed person: no other date of birth on file
        self.activity(c, a)
        self.label("sanctions_name_variant", None, None, "customers", "detect", [c["customer_id"]],
                   "Customer name is a one-letter variant of a sanctions list entry",
                   related=[c["customer_id"], target["entry_id"]])

    # ------------------------------------------------------------ alerts, cases, record stores
    def _alerts_and_cases(self) -> None:
        r = self.r
        by_cust: dict[str, list[dict]] = {}
        for t in self.txns:
            by_cust.setdefault(t["customer_id"], []).append(t)
        pool = [c for c in self.customers if c["relationship_type"] == "account_holder"
                and c["status"] == "active" and c["customer_id"] in by_cust]
        scenarios = ["large_cash", "high_risk_country", "rapid_movement", "unusual_volume", "name_screening"]

        def alert(created: date, decision: str, decided: date | None, cust=None, scenario=None, txs=None) -> dict:
            cust = cust or r.choice(pool)
            if txs is None:
                txs = [t["transaction_id"] for t in by_cust.get(cust["customer_id"], [])
                       if created - timedelta(days=10) <= t["timestamp"].date() <= created][:3]
            a = {"alert_id": self._tmp("AL"), "created_date": created, "customer_id": cust["customer_id"],
                 "scenario": scenario or r.choice(scenarios), "transaction_ids": txs, "decision": decision,
                 "decision_date": decided, "case_id": None}
            self.alerts.append(a)
            return a

        def case(a: dict, filed_after: int | None) -> dict:
            cs = {"case_id": self._tmp("CS"), "customer_id": a["customer_id"], "escalated_date": a["decision_date"],
                  "report_filed_date": a["decision_date"] + timedelta(days=filed_after) if filed_after is not None else None,
                  "report_reference": None}
            if cs["report_filed_date"]:
                cs["report_reference"] = f"STR-{cs['report_filed_date'].year}-{r.randint(1000, 9999)}"
            a["case_id"] = cs["case_id"]
            self.cases.append(cs)
            return cs

        for t in by_cust.values():
            t.sort(key=lambda x: x["timestamp"])
        background = [c for c in pool if c["customer_id"] in self.background_customers]
        self.alert_history(alert, case, by_cust, background, self._label_customers)

        # Alerts planted to test the STR-01 controls (not part of the analyst history the models learn from).
        first_control = len(self.alerts)
        first_label = len(self.labels)
        for _ in range(2):
            created = self._ago(r.randint(70, 80))
            a = alert(created, "not_suspicious", created + timedelta(days=r.randint(self.sla + 15, self.sla + 30)))
            self.label("alert_decided_late", "STR-01", "alerts-decided-on-time", "alerts", "fail", [a["alert_id"]],
                       "Alert decided well after the review deadline")
        a = alert(self._ago(self.sla + 20), "pending", None)
        self.label("alert_backlog", "STR-01", "alerts-decided-on-time", "alerts", "fail", [a["alert_id"]],
                   "Alert still undecided long after the review deadline")
        created = self._ago(r.randint(30, 60))
        a = alert(created, "suspicious", created + timedelta(days=r.randint(2, 10)))
        self.label("suspicious_not_escalated", "STR-01", "suspicious-alerts-escalated", "alerts", "fail",
                   [a["alert_id"]], "Alert judged suspicious but never escalated to a case")
        created = self._ago(r.randint(75, 85))
        a = alert(created, "suspicious", created + timedelta(days=r.randint(2, 8)))
        cs = case(a, self.str_days + 15)
        self.label("report_filed_late", "STR-01", "reports-filed-on-time", "cases", "fail", [cs["case_id"]],
                   "Suspicious transaction report filed after the deadline", related=[cs["case_id"], a["alert_id"]])
        created = self._ago(self.str_days + 30)
        a = alert(created, "suspicious", created + timedelta(days=r.randint(2, 8)))
        cs = case(a, None)
        self.label("report_not_filed", "STR-01", "reports-filed-on-time", "cases", "fail", [cs["case_id"]],
                   "Suspicious case past the reporting deadline with no report filed", related=[cs["case_id"], a["alert_id"]])
        control_labels = {x: lb for lb in self.labels[first_label:] for x in lb.related_ids}
        for a in self.alerts[first_control:]:
            lb = control_labels.get(a["alert_id"]) or control_labels.get(a["case_id"])
            self.alert_truth.append({"alert": a, "truth": "legitimate", "label": lb, "analyst_correct": None,
                                     "control_test": True})
        self._resolve_labels()

    def _label_customers(self, lb: Label) -> list[str]:
        if lb.customers:
            return lb.customers
        out: list[str] = []
        for x in lb.record_ids + lb.related_ids:
            cid = self._owner.get(x)
            if cid and cid not in out:
                out.append(cid)
        return out

    def _resolve_labels(self) -> None:
        """Fill in each label's customers, ground truth and event date where the plant didn't set them."""
        self._owner = {c["customer_id"]: c["customer_id"] for c in self.customers}
        self._owner.update({a["account_id"]: a["customer_id"] for a in self.accounts})
        self._owner.update({t["transaction_id"]: t["customer_id"] for t in self.txns})
        self._owner.update({a["alert_id"]: a["customer_id"] for a in self.alerts})
        self._owner.update({c["case_id"]: c["customer_id"] for c in self.cases})
        when = {t["transaction_id"]: t["timestamp"].date() for t in self.txns}
        when.update({a["alert_id"]: a["created_date"] for a in self.alerts})
        when.update({c["case_id"]: c["escalated_date"] for c in self.cases})
        for lb in self.labels + self.labels3:
            if lb.ground_truth is None:
                rule_red_flag = lb.policy_id in ("TM-01", "TM-02")
                lb.ground_truth = "suspicious" if (rule_red_flag or lb.policy_id is None) else "control_gap"
            if lb.event_date is None:
                dates = [when[x] for x in lb.record_ids + lb.related_ids if x in when]
                lb.event_date = max(dates) if dates else self._ago(1)
            if not lb.customers:
                lb.customers = self._label_customers(lb)

    def _record_stores(self) -> None:
        rows = [("Core banking", ["transactions", "accounts"], 10, "automatic"),
                ("Payments hub", ["wire transfers"], 7, "automatic"),
                ("KYC document store", ["customer due diligence"], 7, "manual"),
                ("Case management", ["alerts", "cases", "reports"], 10, "manual"),
                ("Sanctions screening log", ["screening results"], 6, "automatic"),
                ("Card transactions archive", ["card payments"], 3, "automatic")]
        for name, types, years, mode in rows:
            s = {"store_id": self._tmp("RS"), "system_name": name, "record_types": types,
                 "retention_years": years, "deletion_mode": mode}
            self.stores.append(s)
            if years < self.retention:
                self.label("short_record_retention", "REC-01", "retention-period", "record_stores", "fail",
                           [s["store_id"]], f"{name} deletes records after {years} years")

    # ------------------------------------------------------------ final IDs
    def _finalise_ids(self) -> None:
        r = self.r
        remap: dict[str, str] = {}

        def assign(rows: list[dict], key: str, fmt: str) -> None:
            for i, row in enumerate(rows, 1):
                remap[row[key]] = fmt.format(i)

        r.shuffle(self.customers)
        r.shuffle(self.accounts)
        self.txns.sort(key=lambda t: t["timestamp"])
        self.alerts.sort(key=lambda a: a["created_date"])
        self.cases.sort(key=lambda c: c["escalated_date"])
        assign(self.customers, "customer_id", "C{:05d}")
        assign(self.accounts, "account_id", "A{:06d}")
        assign(self.txns, "transaction_id", "T{:07d}")
        assign(self.alerts, "alert_id", "AL{:05d}")
        assign(self.cases, "case_id", "CS{:04d}")
        assign(self.sanctions, "entry_id", "S{:03d}")
        assign(self.stores, "store_id", "RS{:02d}")
        households = []
        for c in self.customers:
            if c["household_id"] and c["household_id"] not in households:
                households.append(c["household_id"])
        for i, h in enumerate(households, 1):
            remap[h] = f"H{i:05d}"

        def fix(v):
            if isinstance(v, str):
                return remap.get(v, v)
            if isinstance(v, list):
                return [remap.get(x, x) if isinstance(x, str) else x for x in v]
            return v

        for table in (self.customers, self.accounts, self.txns, self.alerts, self.cases, self.sanctions, self.stores):
            for row in table:
                for k, v in row.items():
                    row[k] = fix(v)
        for lb in self.labels + self.labels3:
            lb.record_ids = fix(lb.record_ids)
            lb.related_ids = fix(lb.related_ids)
            lb.customers = fix(lb.customers)
            lb.txn_ids = fix(lb.txn_ids)
        leftovers = [v for t in (self.customers, self.accounts, self.txns, self.alerts, self.cases)
                     for row in t for v in row.values() if isinstance(v, str) and v.startswith("~")]
        if leftovers:
            raise RuntimeError(f"unmapped temporary ids: {leftovers[:3]}")

    # ------------------------------------------------------------ output
    def _cell(self, entity: str, field: str, v) -> str:
        if v is None:
            return ""
        spec = self.model.entities[entity].fields[field]
        if spec.type == "boolean":
            return "true" if v else "false"
        if spec.type == "list":
            return ";".join(v)
        if spec.type == "datetime":
            return v.isoformat(timespec="seconds")
        if spec.type == "date":
            return v.isoformat()
        if spec.type == "number":
            return f"{v:.2f}"
        return str(v)

    def write(self, out_dir: Path) -> dict:
        out_dir = Path(out_dir)
        (out_dir / "labels").mkdir(parents=True, exist_ok=True)
        tables = {"customers": self.customers, "accounts": self.accounts, "transactions": self.txns,
                  "alerts": self.alerts, "cases": self.cases, "sanctions_entries": self.sanctions,
                  "record_stores": self.stores}
        counts = {}
        for entity, rows in tables.items():
            cols = [f for f, s in self.model.entities[entity].fields.items() if not s.derived]
            with (out_dir / f"{entity}.csv").open("w", newline="") as fh:
                w = csv.writer(fh)
                w.writerow(cols)
                for row in rows:
                    w.writerow([self._cell(entity, c, row.get(c)) for c in cols])
            counts[entity] = len(rows)
        labels = self.labels + self.labels3
        label_ids = {id(lb): f"L{i:03d}" for i, lb in enumerate(labels, 1)}
        with (out_dir / "labels" / "planted_cases.csv").open("w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(LABEL_COLUMNS)
            for lb in labels:
                w.writerow([label_ids[id(lb)], lb.typology, lb.policy_id or "", lb.check_id or "", lb.entity,
                            lb.expected_outcome, ";".join(lb.record_ids), ";".join(lb.related_ids), lb.description,
                            lb.ground_truth, lb.event_date.isoformat(), self._split_of(lb.event_date) or ""])
        with (out_dir / "labels" / "alert_truth.csv").open("w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(ALERT_TRUTH_COLUMNS)
            for row in sorted(self.alert_truth, key=lambda x: x["alert"]["alert_id"]):
                a = row["alert"]
                ok = row["analyst_correct"]
                w.writerow([a["alert_id"], row["truth"], label_ids.get(id(row["label"]), "") if row["label"] else "",
                            "" if ok is None else ("true" if ok else "false"), self._split_of(a["created_date"]) or "",
                            "true" if row["control_test"] else "false"])
        by_policy: dict[str, int] = {}
        by_typology: dict[str, int] = {}
        by_split: dict[str, int] = {}
        for lb in labels:
            key = lb.policy_id or "ML-only"
            by_policy[key] = by_policy.get(key, 0) + 1
            by_typology[lb.typology] = by_typology.get(lb.typology, 0) + 1
            sp = self._split_of(lb.event_date) or "none"
            by_split[sp] = by_split.get(sp, 0) + 1
        history = [x for x in self.alert_truth if not x["control_test"]]
        decided = [x for x in history if x["analyst_correct"] is not None]
        manifest = {"generator": "amlengine synthetic v2", "seed": self.seed, "as_of": self.as_of.isoformat(),
                    "history_days": self.days, "profile": self.p.profile_id, "home_country": self.home,
                    "currency": self.cur, "row_counts": counts, "labels": len(labels),
                    "labels_by_policy": dict(sorted(by_policy.items())),
                    "labels_by_typology": dict(sorted(by_typology.items())),
                    "labels_by_split": dict(sorted(by_split.items())),
                    "splits": {k: list(v) for k, v in self.phase3.splits.items()},
                    "alert_history": {
                        "alerts": len(history),
                        "real": sum(x["truth"] == "suspicious" for x in history),
                        "real_share": round(sum(x["truth"] == "suspicious" for x in history) / max(1, len(history)), 4),
                        "pending": len(history) - len(decided),
                        "analyst_error_rate": round(sum(not x["analyst_correct"] for x in decided) / max(1, len(decided)), 4)},
                    "note": "All names, accounts and sanctions entries are fictitious."}
        (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        return manifest


def generate(out_dir: Path, profile: Profile, model: DataModel, **kw) -> dict:
    return Generator(profile, model, **kw).build().write(out_dir)
