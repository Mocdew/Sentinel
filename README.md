# Sentinel

**An AML policy compliance engine.** Sentinel checks whether a bank's anti-money-laundering
programme follows its own policies, finds suspicious activity the rules miss, ranks what
analysts should look at first, and watches regulators for changes. The baseline is the
FATF Recommendations.

Spec: [AML Policy Compliance Engine — Spec](https://claude.ai/artifact/QyQbjNsgm1NB1bbDxdZftT)

Three principles run through the whole system:

- **Rules decide, ML assists.** Pass or fail always comes from a policy rule. Models only flag and rank.
- **Every result explains itself.** Each finding, flag and score carries plain-English reasons.
- **People approve every change.** No policy change, case closure or report filing happens automatically,
  and every run, decision and approval goes into a tamper-evident audit log.

Everything runs on synthetic data. Every name, account number and sanctions entry in this repository is invented.

---

## Status

All five phases are built, and each phase's gate passes on synthetic data. It is **not yet production-ready**:
the policies and models are still waiting for sign-off, and the sign-in is a local demo.

| Phase | What it adds | Gate result |
| --- | --- | --- |
| 1. Foundations | 12 FATF-based policies, country profile, data model, synthetic data with planted cases | 220 planted cases labelled and checked. **Policies: 0 of 12 signed off** |
| 2. Rule engine | Policy checks, reports, hash-chained audit log | **Passed:** 99 of 99 planted breaches caught, 0 unexpected, 0 without a reason |
| 3. ML layer | Anomaly detection, network analysis, sanctions name matching, alert ranking, model governance | **Passed as a test run:** 51% fewer alerts, recall from 38% to 94%. **Models not yet approved** |
| 4. Regulatory watcher | Monitors FATF and UN sources and proposes changes for an officer to approve | **Passed:** 27 of 27 checks on invented test sources. **Live sources not yet contacted** |
| 5. Dashboard | One screen per role, sign-in, role checks, evidence export, bank-readiness pack | **Passed:** 21 of 21 checks, and Gates 2 to 4 still pass |

226 tests pass (`.venv/bin/python -m pytest -q`).

### Gate 3 in numbers

Held-out test window, 13 to 27 Nov 2026. The unit is the customer.

| | Rules alone | Rules + ML | Target |
| --- | ---: | ---: | --- |
| Recall on suspicious customers | 38.3% (36 of 94) | 93.6% (88 of 94) | at least rules alone |
| Alerts per 1,000 transactions | 17.84 | 8.74 (51% fewer) | at least 30% fewer |
| Patterns only ML can see, caught | 0 of 58 | 55 of 58 | at least 70% |
| Precision | 20.4% | 97.0% | reported only |
| Decoys wrongly alerted | 9 of 14 | 2 of 14 | reported only |

The precision is flattering. Ordinary synthetic customers never pay one another, so almost every
payment pattern the network detector finds was planted. In a bank's data it would be much lower.

---

## Quick start

Needs Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
uv venv -p 3.12 .venv
uv pip install -p .venv/bin/python -e ".[dev,ml,watcher,dashboard]"   # macOS: lightgbm may need `brew install libomp`

.venv/bin/amlengine validate                    # check the 12 policy files
.venv/bin/amlengine assess --include-drafts     # run every policy over the synthetic data (a test run)
.venv/bin/amlengine evaluate                    # compare the run with the planted cases (Gate 2)

.venv/bin/amlengine dashboard load              # copy runs into the dashboard database
.venv/bin/amlengine dashboard users add "Your Name" analyst   # asks for a password (12+ characters)
.venv/bin/amlengine dashboard serve             # http://localhost:8501, on this computer only
```

The extras are optional. The rule engine needs only the base install. `ml`, `watcher` and `dashboard`
add the Phase 3, 4 and 5 parts.

---

## How it works

```
 policies/*.yaml ──┐                                   ┌── report.md, findings.csv, results.json
 profiles/*.yaml ──┼──► rule engine ──► findings ──┐   │
 data (7 tables) ──┘                               ├──►├── ranked alert queue (ML) ──► dashboard
                       ML models ────► flags ──────┘   └── audit log (hash-chained)
 FATF / UN sources ──► watcher ──► proposals ──► officer approves ──► new profile / list / policy version
```

### 1. Policies and the country profile

Each policy is a YAML file tied to a FATF Recommendation, with one or more checks written as rules over
the data model (`docs/policy_format.md`). Policies never hard-code numbers: they refer to settings in the
country profile (`profiles/fatf_baseline.yaml`), and each setting is marked as coming from FATF, the
country or the bank. Adopting a country's rules means copying the profile and changing the country and
bank values.

| Area | Policies |
| --- | --- |
| Customer due diligence | CDD-01 to CDD-04, PEP-01, HRC-01 |
| Sanctions and wires | SAN-01, WIR-01 |
| Monitoring | TM-01, TM-02 |
| Reporting and records | STR-01, REC-01 |

`docs/policy_catalogue.md` is the review pack: every policy in plain English, with sign-off lines.

### 2. The rule engine

For each policy check, every record gets **pass**, **fail**, **insufficient evidence** or **not applicable**.
A failed `control` check is a **breach**; a failed `detection` check is a **red flag**. Each finding carries
the message, the reasons, the fix and the evidence values. Every run writes a report and adds an entry
to `audit/audit_log.jsonl`, with the hashes of every input and output file. Each entry holds the hash of
the one before, so any edit to the log shows up in `amlengine audit-verify`.

Only signed-off (`active`) policies run by default. `--include-drafts` also runs drafts and stamps the
report as a test.

### 3. The ML layer

Everything is split by time: days 1 to 60 train, 61 to 75 validation, 76 to 90 test (`config/phase3.yaml`).

| Model | What it finds | How |
| --- | --- | --- |
| Anomaly detection | Customers behaving unlike others in their segment | Isolation Forest on behaviour features, with SHAP reasons |
| Network analysis | Mule rings, circular flows, linked new accounts | Time-ordered payment cycles, fan-in hubs and clusters |
| Sanctions name matching | Spelling variants, transliterations, reordered names | Fuzzy and phonetic matching, adjusted by date of birth and country |
| Alert ranking | Which alerts are likely to be real | LightGBM trained on analyst decisions, using only what was known at the time |

**Governance.** Each model version has a card and a validation report in `docs/models/`. It is used only
after its card is approved, its validation has passed and its file hash matches. Drift checks, analyst
feedback and retraining all produce a new candidate version and never replace an approved one.

### 4. The regulatory watcher

Sources (`config/watcher.yaml`): FATF high-risk jurisdictions, FATF increased monitoring, the UN
Security Council consolidated list, and FATF publications.

1. **Fetch** over https only, respecting robots.txt, waiting between requests and capping the size.
2. **Compare** with the last good copy. If nothing changed, log it and stop.
3. **Read.** If a page's layout has changed, raise an alert rather than reporting "no change".
4. **Propose** each change against what is live: the old value, the new value, the source text and
   the policies affected. Sentences with numbers ("within 14 days") are matched to settings by fixed
   text patterns, with no language model. An obligation that matches no policy becomes a draft-policy proposal.
5. **Decide.** An officer approves or rejects with their name and a reason. An approval creates a new
   version and keeps the old one.

### 5. The dashboard

| Role | Sees | Does |
| --- | --- | --- |
| Compliance analyst | Ranked alert queue; each item's reasons, findings, flags, customer, accounts, transactions | True or false positive, escalate, add notes |
| Compliance officer | Watcher proposals with source text and old and new values | Approve or reject |
| Auditor | Compliance score per policy and per FATF Recommendation, trend across runs, audit trail | Read only; exports evidence packs |
| Data scientist | Model versions, validation, drift, analyst feedback volume | Retrains (makes a candidate that still needs approval) |

Permissions are enforced in the service layer, not just by hiding buttons, and every action goes into the
audit log. Names, dates of birth and account numbers are masked for roles that don't need them.

The sign-in is a demo. Users are kept in a local, git-ignored file with salted password hashes. Five
failed attempts lock a name for 15 minutes, and a session ends after 30 minutes idle. A bank would use its
own single sign-on. The database is SQLite, and switching to PostgreSQL means changing `database_url`.

---

## Commands

| Task | Command |
| --- | --- |
| Check policies | `amlengine validate` |
| Write the policy review pack | `amlengine catalogue` |
| Generate synthetic data | `amlengine generate --as-of 2026-11-28` |
| Check data and labels | `amlengine check-data` |
| Run the policies | `amlengine assess --include-drafts` (add `--ml` for the models) |
| Run Gate 2, and Gate 3 if the run used ML | `amlengine evaluate` |
| Verify the audit log | `amlengine audit-verify` |
| Rules-alone baseline | `amlengine baseline` |
| Build, list, validate or retrain models | `amlengine models build anomaly`, `models list`, `models validate`, `models retrain ranking` |
| Check for drift | `amlengine models drift` |
| Record an analyst decision | `amlengine feedback AL00123 true_positive --note "confirmed"` |
| Check the regulators' sources | `amlengine watch run --offline <dir>` or `watch run --live` |
| Review a proposal | `amlengine watch list`, `watch show WP-0001` |
| Decide on a proposal | `amlengine watch approve WP-0001 --by "Name" --note "reason"` (or `reject`) |
| Run Gate 4 | `amlengine watch gate` |
| Load the dashboard database | `amlengine dashboard load` |
| Manage sign-ins | `amlengine dashboard users add NAME ROLE`, `users list`, `users remove NAME` |
| Start the dashboard | `amlengine dashboard serve` |
| Run Gate 5 | `amlengine dashboard gate` |
| Load the IBM benchmark | `amlengine benchmark-load --path HI-Small_Trans.csv` |

Run every command as `.venv/bin/amlengine`. The gate commands work in a temporary folder and change nothing real.

---

## Synthetic data

`amlengine generate` (seed 42) builds 1,713 customers, 1,951 accounts, 112,566 transactions over 90 days,
1,770 alerts with analyst decisions, cases, a fictitious sanctions list and record stores. The background
population passes every policy. Problems are planted on top of it and listed in `labels/planted_cases.csv`:

- 220 labelled cases in all:
  - 135 suspicious patterns: policy breaches, mule rings, circular flows, sanctions name variants,
    structuring and pass-through
  - 39 control gaps
  - 46 decoys that look suspicious but aren't, such as payroll, family transfers, seasonal cash or a
    namesake, used to measure false alarms (14 of them fall in the test window)
- `labels/alert_truth.csv`: the real answer behind each historical alert, kept out of `alerts.csv`

IDs are shuffled so planted records can't be spotted by their number. An outside benchmark,
`amlengine benchmark-load`, reads IBM's *Transactions for Anti Money Laundering* dataset if you supply a
copy. The project never downloads it.

---

## Repository layout

| Path | Contents |
| --- | --- |
| `policies/` | The 12 policies; `policies/drafts/` holds watcher drafts, which the engine doesn't run |
| `profiles/fatf_baseline.yaml` | Country profile, with a version number and changelog |
| `schema/data_model.yaml` | The 7 tables, their fields, links and derived features |
| `config/` | `phase3.yaml` (models, split, Gate 3), `watcher.yaml` (sources), `dashboard.yaml` (database, roles) |
| `amlengine/` | The package: rule engine, reports, audit log, generator, CLI |
| `amlengine/ml/` | Anomaly, network, names, ranking, governance |
| `amlengine/watcher/` | Fetching, readers, change detection, proposals, approval, Gate 4 |
| `amlengine/dashboard/` | Database, connectors, services and role checks, sign-in, screens, Gate 5 |
| `docs/` | Policy format, policy catalogue, model cards, `bank_readiness.md` |
| `data/synthetic/` | The seed-42 dataset with its labels |
| `tests/` | 226 tests; `tests/fixtures/watcher/` holds invented copies of the watcher's sources |

These folders are not kept in version control:

| Folder | Contents |
| --- | --- |
| `reports/` | Run outputs |
| `audit/` | The audit log |
| `models/` | Model files |
| `watch/` | Watcher state; real sanctions lists name real people, so they stay out of version control |
| `dashboard/` | Dashboard database, users file and evidence packs |

---

## Sign-offs and open items

The full list, with who does what, is in [`docs/bank_readiness.md`](docs/bank_readiness.md). In short:

- [ ] **Policies.** Each owner reviews their policy in `docs/policy_catalogue.md`, then sets `review.reviewed_by`,
      `review.reviewed_on` and `status: active` in the file. Rerun Gate 2 afterwards.
- [ ] **Models.** Each owner reads the card and validation report in `docs/models/`, then sets `status: approved`,
      `approved_by` and `approved_on`. `assess --ml` refuses unapproved models.
- [ ] **Gate 3 target.** Confirm "the same recall with at least 30% fewer alerts".
- [ ] **IBM licence.** Check it before using or publishing any IBM results.
- [ ] **Label source.** The ranking model learns from a synthetic alert history; a bank's real decisions would replace it.
- [ ] **First live watcher run.** Confirm the FATF page addresses, and replace the high-risk country list
      (`KP, IR, MM`, entered from memory) and the empty increased-monitoring list with approved live values.
- [ ] **Bank deployment.** Single sign-on, PostgreSQL, connectors to the bank's systems, and a national
      country profile.

## Known limits

- The synthetic results are optimistic, precision especially. Measure again on real history before relying on any number.
- The reporting deadline, KYC refresh cycles, and structuring and pass-through settings are placeholders,
  marked `set_by: country` or `bank`.
- The watcher reads regulations with fixed text patterns. Whether a bank would allow a language model to
  help is an open question.
- The dashboard is a Streamlit tool for analysts, not a full web app.
