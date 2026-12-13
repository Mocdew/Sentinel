# Sentinel

### An AML compliance engine that shows its work

> **In one sentence:** Sentinel checks whether a bank's anti-money-laundering (AML) programme
> actually follows the bank's own policies, using the [FATF Recommendations](https://www.fatf-gafi.org/en/topics/fatf-recommendations.html)
> as the baseline, and it explains every finding in plain English.

🌐 **Live demo: [sentinel-ashy-delta.vercel.app](https://sentinel-ashy-delta.vercel.app)**. Pick a demo account on the
sign-in page to try each role. It runs on invented data, and anything you do there is cleared when the app restarts.

📐 Full design: [AML Policy Compliance Engine — Spec](https://claude.ai/artifact/QyQbjNsgm1NB1bbDxdZftT)

---

## The 30-second version

Think of a bank's AML policies as a **rulebook**, and the bank's data (customers, accounts,
transactions, alerts, cases) as **game footage**. Sentinel is the referee:

| | Sentinel's job | Who has the final say |
| --- | --- | --- |
| ⚖️ **Rules** | Watch the footage and call every foul, with the reason | The rulebook (12 policies) |
| 🔎 **ML** | Spot suspicious plays the rulebook doesn't cover, and sort the pile so the worst comes first | A human analyst |
| 📡 **Watcher** | Read the regulators' websites and suggest rulebook updates | A compliance officer |
| 🧾 **Audit log** | Record every call so nobody can quietly change the result later | An auditor |
| 🖥️ **Dashboard** | Give each person one screen with only the tools for their job | The role permissions |

Four promises run through all of it:

1. **Rules decide; ML only flags and ranks.** A model never turns a pass into a fail.
2. **Machines draft; people approve.** No model, policy or regulatory change goes live without a named person signing it off.
3. **No finding without a reason.** Every result carries the "why", the evidence and the fix.
4. **Nothing changes quietly.** Every run, decision and sign-in is hashed into a tamper-evident audit chain.

---

## Pick your path

You don't need to read this whole file. Start where you are:

| I am... | Read this | Then try |
| --- | --- | --- |
| 🌐 **Just want to look** | [The live demo](https://sentinel-ashy-delta.vercel.app): sign in with a demo account | [The dashboard](#the-dashboard-phases-5-and-6) explains each screen |
| 👀 **Curious / new to AML** | [The 30-second version](#the-30-second-version), [Glossary](#glossary) | [Follow one transaction](#follow-one-suspicious-transaction) |
| 💻 **A developer** | [Get it running](#get-it-running-in-3-steps), [Where things live](#where-things-live) | [I want to...](#i-want-to) |
| 🧑‍⚖️ **A compliance analyst or officer** | [The dashboard](#the-dashboard-phases-5-and-6), [The watcher](#the-regulatory-watcher-phase-4) | [Signing off a policy](#signing-off-a-policy) |
| 📊 **A data scientist** | [The ML layer](#the-ml-layer-phase-3), [Gate 3 results](#scoreboard) | [Approving a model](#approving-a-model) |
| 🔐 **An auditor or reviewer** | [Scoreboard](#scoreboard), [What's not real yet](#whats-not-real-yet) | `amlengine audit-verify` |

---

## Follow one suspicious transaction

The fastest way to understand Sentinel is to watch it catch someone. Meet a fictional customer who
deposits cash **just under the reporting threshold, again and again** (a classic trick called *structuring*).

```mermaid
flowchart LR
    A[💵 Cash deposits<br/>just under the limit] --> B[📥 Load & validate<br/>against the data model]
    B --> C[🧮 Derive features<br/>24h totals, structuring counts]
    C --> D{⚖️ Policy TM-01<br/>Structuring}
    D -- fail --> E[🚩 Red flag<br/>with reasons + evidence]
    C --> F[🔎 ML layer<br/>anomaly, network, names]
    F --> G[📈 Ranker puts it<br/>near the top of the queue]
    E --> G
    G --> H[🧑‍💼 Analyst decides:<br/>true / false positive / escalate]
    H --> I[🧾 Audit log<br/>hashes every input + output]
    H --> J[🔁 Decision feeds<br/>the next ranking model]
```

What happens at each step:

1. **Load.** The dataset is checked against `schema/data_model.yaml` (7 tables, their fields and links).
2. **Derive.** Sentinel computes the numbers policies need: 24-hour totals, structuring counts, pass-through ratios, days to decision or report.
3. **Check.** Every selected policy runs over its table. Each record gets one of four results:
   **pass**, **fail**, **insufficient evidence** (data missing) or **not applicable**.
4. **Label it.** A failure of a `control` policy is a **breach**. A failure of a `detection` policy (like TM-01) is a **red flag** to investigate.
5. **Explain.** The finding carries the policy's message, the plain-English reasons, the fix and the evidence values.
6. **Rank.** The ML layer adds its own flags and orders the analyst's queue, every score with its reasons.
7. **Record.** The audit log stores the hashes of every input (data, policies, profile) and every output.

> By default only signed-off (`active`) policies run. `--include-drafts` runs drafts too and stamps the report as a **test**.

---

## The rulebook: 12 policies

Each policy is one YAML file in `policies/`, tied to a FATF Recommendation.
Plain-English versions with sign-off lines are in `docs/policy_catalogue.md`.

| Area | ID | What it checks | Kind |
| --- | --- | --- | --- |
| **Know your customer** | CDD-01 | Identity verified before the account goes active | control |
| | CDD-02 | Every active customer has a risk rating | control |
| | CDD-03 | Large one-off transactions trigger due diligence | control |
| | CDD-04 | KYC refreshed on schedule by risk level | control |
| | HRC-01 | Enhanced checks for business linked to FATF high-risk countries | control |
| | PEP-01 | Politically exposed persons get senior approval and enhanced checks | control |
| **Monitoring** | TM-01 | Structuring: repeated cash deposits just under a threshold | detection |
| | TM-02 | Pass-through: money moved straight out after it arrives | detection |
| **Sanctions & wires** | SAN-01 | Customers and wires screened against sanctions lists | control |
| | WIR-01 | Cross-border wires carry full sender and recipient details | control |
| **Reporting & records** | STR-01 | Suspicious activity escalated and reported promptly | control |
| | REC-01 | AML records kept for at least five years | control |

---

## Scoreboard

The project was built in six phases. Each phase ends at a **gate**: a test it must pass before the next begins.

```
Phase 1  Policies & data         ████████████████████  built   · awaiting policy review
Phase 2  Rule engine & reports   ████████████████████  built   · gate passed on draft policies
Phase 3  ML layer                ████████████████████  built   · gate passed as a test run
Phase 4  Regulatory watcher      ████████████████████  built   · gate passed on invented sources
Phase 5  Dashboard & readiness   ████████████████████  built   · gate passed (demo sign-in)
Phase 6  Web screens             ████████████████████  built   · gate passed · live demo on Vercel
```

**Everything is built. What's left is human sign-off and real-world connections.**

<details>
<summary><b>Gate 1 — policies reviewed, planted cases labelled</b></summary>

- [x] Planted cases labelled: the original 46 labels cover all 12 policies plus 3 ML-only patterns (phase 3 adds more; 220 in all). Tests confirm every label matches the data exactly.
- [ ] Policies reviewed: **0 of 12 signed off** (see `docs/policy_catalogue.md`)

</details>

<details>
<summary><b>Gate 2 — every planted breach caught, every finding explained</b></summary>

- [x] All planted breaches and data gaps caught: **99 of 99** on the phase 3 dataset (45 of 45 before it). 0 missed, 0 unexpected, 0 without a reason. Also checked on 3 more random datasets in the tests.
- [ ] Repeat on signed-off policies once the phase 1 review is done

</details>

<details>
<summary><b>Gate 3 — fewer alerts than rules alone, at the same catch rate</b></summary>

Measured on the held-out test window (13 to 27 Nov 2026):

| Test window | Rules alone | Rules + ML | Target |
| --- | ---: | ---: | --- |
| Recall on suspicious customers | 38.3% (36 of 94) | **93.6%** (88 of 94) | at least rules alone |
| Alerts per 1,000 transactions | 17.84 | **8.74** (51% fewer) | at least 30% fewer |
| ML-only patterns rules miss, caught | 0 of 58 | **55 of 58** (94.8%) | at least 70% |
| Precision | 20.4% | 97.0% | reported |
| Decoys wrongly alerted | 9 of 14 | 2 of 14 | reported |

> ⚠️ **Read the precision with care.** In the synthetic data, ordinary customers never pay one another,
> so almost every structure the network detector finds is planted. In a real bank it would be much lower.

- [x] Passed on synthetic data as a **test run**: the four models are candidates (not yet approved) and the policies are drafts
- [ ] Approve the four model versions in their cards (`docs/models/`), then rerun with approved models only
- [ ] Repeat on the IBM benchmark once its licence is checked (network detection only; the IBM data has no alerts or KYC)

</details>

<details>
<summary><b>Gate 4 — a planted regulatory change produces the right proposal, end to end</b></summary>

Run with `amlengine watch gate`.

- [x] **27 of 27 checks passed.** Each of the 8 planted changes (a country added and removed, a monitoring-list change, a UN entry added, removed and amended, a new retention period in a publication, a publication that matches no policy) gives exactly the right proposal and nothing else. Approvals become new versions and the next run uses them (a customer in the newly listed country fails HRC-01). The rejected change stays out. Unchanged sources propose nothing. A broken page raises an alert. No check changes anything by itself. The audit chain is intact.
- [ ] First `watch run --live`, to confirm the FATF page addresses and layouts (they move after each plenary)
- [ ] Replace the country lists entered from memory with approved proposals from the live sources

</details>

<details>
<summary><b>Gate 5 — each role can do its job on the dashboard, and only its job</b></summary>

Run with `amlengine dashboard gate`. Since step 6.7 it drives the roles through the web API instead of the retired Streamlit screens; the checks are the same.

- [x] **21 of 21 checks passed.** Sign-in is required and a wrong password gets nothing. Each of the four roles sees only its own screen and completes its tasks through the real sign-in (analyst decides and escalates, officer approves and rejects, auditor reads scores and exports evidence, data scientist retrains). 12 cross-role attempts are refused. Every action and sign-in is in the audit log and the chain is intact. No score or finding lacks reasons (3,248 items across every real run). Gates 2, 3 and 4 still pass.
- [ ] Replace the demo sign-in with the bank's single sign-on, plus the remaining items in `docs/bank_readiness.md`

</details>

<details>
<summary><b>Gate 6 — the web screens do each role's job through the same rules</b></summary>

Run with `amlengine api gate`.

- [x] **12 of 12 checks passed.** Every API route is in the gate's permission table; each refuses no session (401) and every role outside its permissions (403). Personal data is masked through the API in the queue, the case file (including notes) and the audit trail. Each of 7 writes adds exactly one action row and one audit entry; sign-in, sign-out and each session ending add one entry. Writes without the `X-Sentinel` header and expired sessions are refused; the lockout holds. The same decision through the service layer and through the API leaves the same rows. The screens build and the API serves them with its security headers. Gate 5 still passes.
- [x] Browser smoke test, by hand: each role signs in, does its main action and still sees it after a reload
- [x] Streamlit retired (step 6.7): the web screens are the only screens; the rules, database and audit log are the same

</details>

---

## Get it running in 3 steps

You need Python 3.11+ and [uv](https://docs.astral.sh/uv/).

**1. Install**

```bash
uv venv -p 3.12 .venv && uv pip install -p .venv/bin/python -e ".[dev]"
```

**2. Make some data and check it**

```bash
.venv/bin/amlengine generate --as-of 2026-11-28     # rebuild data/ (already in the repo; same result)
.venv/bin/amlengine assess --include-drafts         # run all 12 policies (a test run)
.venv/bin/amlengine evaluate                        # did it catch every planted case?
```

**3. Open the result** in `reports/<run>/report.md`.

Want the full stack (ML, watcher, dashboard and its web screens)? Install the extras once:

```bash
uv pip install -p .venv/bin/python -e ".[dev,ml,watcher,dashboard,api]"
```

> 🍎 On macOS, lightgbm may need `brew install libomp`.

---

## I want to...

Every command below starts with `.venv/bin/amlengine`.

### ...work with the rules

| I want to... | Run |
| --- | --- |
| Check all policy files are valid | `validate` |
| Rebuild the plain-English policy pack | `catalogue` |
| Build the synthetic dataset | `generate --as-of 2026-11-28` |
| Check the dataset and its labels | `check-data` |
| Run all policies, drafts included | `assess --include-drafts` |
| Compare the latest run with the planted labels | `evaluate` |
| Prove the audit log hasn't been altered | `audit-verify` |
| Run the tests | `.venv/bin/python -m pytest -q` *(not an amlengine command)* |

### ...work with the models *(needs the `ml` extra)*

| I want to... | Run |
| --- | --- |
| Measure rules alone on the test window | `baseline` → `reports/baseline.json` |
| Build and validate a candidate model | `models build anomaly` *(also `network`, `names`, `ranking`)* |
| See versions and which are approved | `models list` |
| Re-run every latest version on the test window | `models validate` |
| Run rules + **approved** models | `assess --include-drafts --ml` |
| Same, but allow unapproved models (test run) | `assess --include-drafts --ml --include-candidate-models` |
| Check for drift ("review needed"?) | `models drift` |
| Record an analyst decision for retraining | `feedback AL00123 true_positive --note "confirmed"` |
| Retrain (the approved version stays in use) | `models retrain ranking` |
| Load the IBM benchmark, if you have a copy | `benchmark-load --path HI-Small_Trans.csv` |

`evaluate` checks Gate 2, and Gate 3 too when the run used `--ml`.

### ...watch the regulators *(needs the `watcher` extra)*

| I want to... | Run |
| --- | --- |
| Check local copies of the sources | `watch run --offline tests/fixtures/watcher/v1` |
| Fetch the official sources | `watch run --live` *(https only, robots.txt respected, rate limited)* |
| See proposals waiting for a decision | `watch list` *(`--all` for decided ones)* |
| Inspect one proposal | `watch show WP-0001` |
| Approve a proposal | `watch approve WP-0001 --by "A. Officer" --note "checked against the FATF statement"` |
| Reject a proposal | `watch reject WP-0002 --by "A. Officer" --note "not adopted locally"` |
| Run Gate 4 (in a temporary folder; touches nothing real) | `watch gate` |

### ...manage the dashboard's data and sign-ins *(needs the `dashboard` extra)*

| I want to... | Run |
| --- | --- |
| Copy new runs into the dashboard database | `dashboard load` |
| Add a user (asks for a 12+ character password) | `dashboard users add "A. Analyst" analyst` |
| List users | `dashboard users list` |
| Remove a user | `dashboard users remove "A. Analyst"` |
| Run Gate 5 (in a temporary folder) | `dashboard gate` |

Roles: `analyst`, `officer`, `auditor`, `data_scientist`.

### ...use the web screens *(needs the `api` and `dashboard` extras, and Node for the build)*

| I want to... | Run |
| --- | --- |
| Build the screens (once, and after each change in `web/`) | `cd web && npm install && npm run build` |
| Start screens and API at http://127.0.0.1:8000 (this computer only) | `api serve` |
| Try it on a separate copy with invented proposals | `api serve --demo` *(copy kept in `dashboard/demo`)* |
| Run Gate 6 (in a temporary folder; builds the screens) | `api gate` |

Sign in with an account from `dashboard users add`, or with a demo account: `api serve` creates one per role from `demo_accounts` in `config/dashboard.yaml` (analyst / analyst-demo-2026, officer / officer-demo-2026, auditor / auditor-demo-2026, datascientist / datasci-demo-2026) and lists them on the sign-in page. Delete that block before real use. The old Streamlit screens (`dashboard serve`) are retired.

### ...put it online *(Vercel, no database to set up)*

| I want to... | Run |
| --- | --- |
| Build the folder to deploy (code, model results, models, built screens) | `api bundle` → `build/vercel` |
| Deploy it (needs your Vercel login) | `cd build/vercel && npx vercel deploy --prod` |
| Deploy a preview behind Vercel sign-in first | `cd build/vercel && npx vercel deploy` |

On Vercel, the app copies the bundle into temporary storage when it starts and rebuilds its working copy from the
model results, so there is no database to set up. It is a demo: the invented watcher proposals are used, retraining
runs only locally, and what people do there is lost when Vercel restarts the app. Your real database, audit log,
users and analyst feedback are never in the bundle. After a new run or a code change, bundle and deploy again.
Details: `docs/vercel_deploy_spec.md`.

---

## Where things live

```
Sentinel/
├── policies/                 📘 The 12 policies, one YAML each, tied to FATF
│   └── drafts/                  Watcher-proposed policies an officer accepted (not run until completed and moved)
├── profiles/fatf_baseline.yaml  🌍 FATF numbers + placeholders countries and banks set
├── schema/data_model.yaml    🗂️  The 7 tables, their fields, links and derived features
├── config/
│   ├── phase3.yaml              ML settings: time split, measurement, Gate 3 targets, every model setting
│   ├── watcher.yaml             Sources, fetch limits, sentence-to-setting mappings
│   └── dashboard.yaml           Database URL, users file, roles and their permissions
├── amlengine/                ⚙️  The Python package: checker, generator, rule engine, reports, audit log
│   ├── ml/                      Anomaly, network, name matching, ranking, governance
│   ├── watcher/                 Fetching, reading, change detection, proposals, approval
│   ├── dashboard/               Database, evidence connectors, role checks, sign-in, the rules every screen uses
│   └── api/                     The web API: sessions, routes over the dashboard services, demo mode, Gate 6, Vercel bundle
├── web/                      🖥️  The web screens (React + Vite); `npm run build` makes web/dist, which `api serve` serves
├── docs/
│   ├── policy_format.md         How a policy file works (for reviewers)
│   ├── policy_catalogue.md      Generated review pack with sign-off lines
│   ├── bank_readiness.md        What a real bank deployment needs beyond the demo
│   ├── vercel_deploy_spec.md    How the online demo is built and deployed
│   └── models/                  One card per model version + validation/ reports
├── data/                     🧪 The seed-42 dataset with its labels (labels/); rebuild with `amlengine generate --as-of 2026-11-28`
├── tests/                    ✅ 289 tests, including independent label-vs-data checks
│
│   ── not kept in version control ──
├── data/feedback/               Analyst decisions recorded with `amlengine feedback`
├── models/                      Saved model files (each hash is in its card and the audit log)
├── reports/<run>/               report.md, findings.csv, results.json, evaluation.md
├── audit/audit_log.jsonl        The tamper-evident log
├── watch/                       Watcher state and reference lists (real lists name real people)
├── dashboard/                   Dashboard database, users file, evidence packs
└── build/vercel/                The folder `api bundle` makes to deploy
```

---

## How each part works

### The synthetic dataset

`generate` (seed 42) builds a pretend bank: **1,713 customers, 1,951 accounts and 112,566 transactions over 90 days**,
plus 1,770 alerts with analyst decisions, cases, a fictitious sanctions list and record stores.
It is kept in version control in `data/`, so a fresh clone is ready to run; the same command always rebuilds the same data.

It works like a "spot the difference" puzzle:

- The **background population** passes every policy.
- **Problems are planted** on fresh customers and listed in `labels/planted_cases.csv`:
  - `record_ids` — the exact records each check should fail (or flag)
  - `expected_outcome` — `fail`, `insufficient_evidence` (data missing), or `detect` (ML-only patterns)
- **220 labelled cases** in all: 135 suspicious patterns (policy breaches, mule rings, circular flows,
  sanctions name variants, structuring and pass-through), 39 control gaps, and 46 decoys that look
  suspicious but aren't (payroll, family transfers, seasonal cash, a namesake), used to measure false alarms.
- **IDs are shuffled**, so planted records can't be spotted by their number.
- `labels/alert_truth.csv` holds the real answer behind each alert, kept out of `alerts.csv`.

Every name, account number and sanctions entry is invented.

### The ML layer (phase 3)

> Rules decide pass or fail. ML only flags and ranks, and every score carries its reasons.

| Piece | What it does |
| --- | --- |
| **Time split** | Days 1–60 train, 61–75 validation, 76–90 test. Models learn from the past, thresholds are set on validation, results are reported on test. No random splits. |
| **Measurement** | The unit is the customer: a suspicious customer is caught if an alert or flag lands on them inside the window. One alert per customer, per source, per day. |
| **Anomaly detection** | Isolation Forest per segment on behaviour features (`amlengine/behaviour.py`, documented under `behaviour_features` in the data model). Threshold from an alert budget. |
| **Network analysis** | Time-ordered payment cycles, fan-in hubs fed by new or pass-through accounts, and clusters of linked new accounts. Each flag lists the accounts in order. |
| **Name matching** | Clean-up, a transliteration skeleton and fuzzy scoring against sanctions names and aliases, adjusted by date of birth and country. Tuned for recall first. It never sets SAN-01's result. |
| **Priority & ranking** | A transparent priority for every finding and flag. A LightGBM ranker trained on analyst decisions orders the queue, with SHAP reasons, using only what was known when each item was raised. |
| **Governance** | Model cards, validation against agreed pass marks and the previous version, approval in the card, drift checks, analyst feedback, and retraining that never replaces an approved model. |

### The regulatory watcher (phase 4)

> The watcher drafts; a compliance officer decides. Nothing it finds is live until `watch approve`.

```mermaid
flowchart LR
    F[Fetch] --> C{Changed?}
    C -- same hash --> U[Log 'unchanged', stop]
    C -- yes --> R{Readable?}
    R -- layout changed --> X[Alert, keep copy aside]
    R -- yes --> P[Propose one change]
    P --> D{Officer decides}
    D -- approve --> V[New version goes live]
    D -- reject --> K[Reason kept, never re-proposed]
```

1. **Fetch** each source in `config/watcher.yaml`: FATF call for action, FATF increased monitoring, the UN
   consolidated list (its official XML download) and FATF publications. Live runs fetch https only, respect
   robots.txt, wait between requests to a host, send a generic client name and cap the size.
2. **Compare** with the last good saved copy. Same hash: log "unchanged" and stop.
3. **Read** it. A page whose layout changed raises an alert (`watch run` exits 1). That copy is kept aside and
   never becomes the baseline.
4. **Propose** one change at a time, compared with what is live: country lists against the profile setting
   they feed, the UN list against the live reference list, publications against the last copy.
   - Obligation sentences with numbers ("within 14 days", "at least five years") are matched to settings by fixed word patterns and units, **with no language model**.
   - An obligation that matches nothing becomes a draft-new-policy proposal.
   - The same change is never proposed twice, a rejected one is not proposed again, and a change the source drops is withdrawn.
5. **Decide.** Approving needs a named officer and a note, and re-checks the proposal against what is live. It then applies as a new version:
   - the profile gets a version number and a changelog entry (old file kept in `watch/history/`)
   - a list gets a new version
   - a draft policy lands in `policies/drafts/`

   Rejecting keeps the reason. Every check, alert, proposal and decision is in the audit log.

### The dashboard (phases 5 and 6)

One screen per role, in the web screens (`web/`, served by `amlengine api serve`). The analyst's ranked queue is the main one.

| Role | Sees | Does |
| --- | --- | --- |
| 🧑‍💼 **Compliance analyst** | Ranked queue; each item's reasons, rule findings, ML flags, customer profile, accounts, transactions | True or false positive, escalate, note |
| 🧑‍⚖️ **Compliance officer** | Watcher proposals with source text and old and new values | Approve or reject, through the watcher's own checks |
| 🔐 **Auditor** | Compliance score per policy and per FATF Recommendation, trend across runs, audit trail with chain check | Read only; exports an evidence pack (outputs, audit entries, hashes) |
| 📊 **Data scientist** | Model versions and why each may or may not be used, validation checks, analyst feedback volume, drift | Retrains, making a new candidate that still needs approval |

- **Permissions are enforced, not just hidden.** Every action is checked against the role's permissions in `config/dashboard.yaml` in the service layer, and written to the dashboard log and the audit log.
- **Feedback loops back.** Decisions on scenario items are recorded as the decision on their alerts, which is what the ranking model retrains on. Decisions on rule and ML items are kept in the dashboard log.
- **Sign-in (demo).** A local, git-ignored users file with salted scrypt hashes. Five failed attempts lock a name for 15 minutes; a session ends after 30 minutes idle. A bank replaces this with its single sign-on.
- **Personal data is masked.** Names, dates of birth and account numbers are hidden for roles without `sees_personal_data`, including customer names inside audit-log details.
- **Database.** SQLite for the demo. Switch to PostgreSQL by changing `database_url` (the code uses SQLAlchemy Core). The online demo needs neither: it rebuilds a temporary SQLite copy from the model results each time it starts.

---

## Sign-off procedures

### Signing off a policy

1. The policy owner reads it in `docs/policy_catalogue.md`.
2. In the policy's YAML file, they set `review.reviewed_by`, `review.reviewed_on` and `status: active`.

`amlengine validate` refuses an active policy with no reviewer.

### Approving a model

1. The model owner reads the version's card in `docs/models/` and its validation report.
2. In the card's header, they set `status: approved`, `approved_by` and `approved_on`.

`assess --ml` refuses a version whose card isn't approved, whose validation didn't pass, or whose hash doesn't match the model file.

---

## What's not real yet

Honesty section. These are known gaps, not surprises.

**Placeholders in the data and config**

- The FATF high-risk country list (`KP, IR, MM`) was entered from memory, and the increased-monitoring list is empty. A first live watcher run proposes the current lists for an officer to approve.
- The FATF page addresses and section headings in `config/watcher.yaml` are to be confirmed on the first live run. The UN list address is the UN's official XML download.
- The test sources in `tests/fixtures/watcher/` are invented, not the real FATF or UN lists.
- Reporting deadline, KYC refresh cycles, structuring and pass-through settings are illustrative and marked `set_by: country` or `bank`.

**The online demo**

- It is public, and the demo sign-ins (with their passwords) are shown on the sign-in page and in `config/dashboard.yaml`. Delete the `demo_accounts` block before any real use.
- What people do there (decisions, notes, approvals, audit entries) is lost when Vercel restarts the app, and a restart may sign people out.

**Assumptions still to confirm**

- **Gate 3 target:** the same recall as rules alone with at least 30% fewer alerts, and at least 70% of the ML-only patterns rules miss (`gate` in `config/phase3.yaml`).
- **Label source:** the ranking model learns from a synthetic alert history (analyst decisions about 5% wrong). A bank's real decisions would replace it.
- **Watcher, no language model:** obligation sentences are read by fixed text patterns. Whether a bank would allow a language model to help read regulations is still an open question in the spec.
- **Watcher, live sources:** the gate used invented local copies only. The first live run is to be agreed before it happens.

**Outside benchmark: the IBM AML dataset**

`amlengine benchmark-load --path <file>` reads a copy of IBM's *Transactions for Anti Money Laundering*
dataset (published on Kaggle) and maps it onto Sentinel's transaction schema, keeping its laundering label.
The project never downloads it, and every command skips it cleanly when the file isn't there.

> ⚠️ **Licence: still to check.** The IBM data is used only if its licence allows a portfolio project.
> Check the licence on the dataset's Kaggle page before using or publishing any results on it.

---

## Glossary

| Term | Meaning |
| --- | --- |
| **AML** | Anti-money laundering: the rules and checks that stop criminals moving dirty money through a bank |
| **FATF** | Financial Action Task Force, the international body whose 40 Recommendations most countries' AML laws follow |
| **KYC / CDD** | Know your customer / customer due diligence: verifying who a customer is and how risky they are |
| **PEP** | Politically exposed person: someone in (or close to) public office, who needs extra checks |
| **STR** | Suspicious transaction report, sent to the authorities when activity looks like laundering |
| **Structuring** | Splitting cash into deposits just under a reporting threshold to avoid scrutiny |
| **Pass-through** | Money that arrives in an account and leaves again almost straight away |
| **Control vs detection** | A *control* policy failure is a breach of process; a *detection* policy failure is a red flag to investigate |
| **Gate** | A pass/fail test at the end of each build phase |
| **Recall / precision** | Recall: share of real suspects caught. Precision: share of alerts that were real suspects |
| **Drift** | When live data stops looking like the data a model was trained on |
| **Model card** | A model version's ID card: what it does, how it scored, and who approved it |
