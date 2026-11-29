# AML Policy Compliance Engine

Checks whether a bank's anti-money-laundering programme follows its own
policies, using the FATF Recommendations as the baseline. Spec:
[AML Policy Compliance Engine — Spec](https://claude.ai/artifact/QyQbjNsgm1NB1bbDxdZftT).

## Status: all five phases built

| Phase | What | State |
| --- | --- | --- |
| 1 | Policies, country profile, data model, synthetic data with planted cases | **Built; awaiting policy review** |
| 2 | Rule engine, reports, audit trail | **Built; gate passed on draft policies** |
| 3 | ML layer: anomaly, network, name matching, ranking, governance | **Built; Gate 3 passed as a test run (models not yet approved)** |
| 4 | Regulatory watcher | **Built; Gate 4 passed on invented test sources (live sources not yet contacted)** |
| 5 | Dashboard and bank readiness | **Built; Gate 5 passed (sign-in is a local demo; readiness pack in `docs/bank_readiness.md`)** |

**Phase 1 gate:** policies reviewed, planted cases labelled.

- [x] Planted cases labelled: the original 46 labels cover all 12 policies plus 3 ML-only patterns (phase 3 adds more; 220 in all); tests confirm every label matches the data exactly
- [ ] Policies reviewed: 0 of 12 signed off (see `docs/policy_catalogue.md`)

**Phase 2 gate:** every planted breach caught, every finding explained.

- [x] All planted breaches and data gaps caught (99 of 99 on the phase 3 dataset; 45 of 45 before it), 0 missed, 0 unexpected findings, 0 findings without a reason (also checked on 3 more random datasets in the tests)
- [ ] Repeat on signed-off policies once phase 1 review is done

**Phase 3 gate (Gate 3):** fewer alerts than rules alone at the same catch rate, on the held-out test window (13 to 27 Nov 2026).

| Test window | Rules alone | Rules + ML | Target |
| --- | ---: | ---: | --- |
| Recall on suspicious customers | 38.3% (36 of 94) | 93.6% (88 of 94) | at least rules alone |
| Alerts per 1,000 transactions | 17.84 | 8.74 (51% fewer) | at least 30% fewer |
| ML-only patterns rules miss, caught | 0 of 58 | 55 of 58 (94.8%) | at least 70% |
| Precision | 20.4% | 97.0% | reported |
| Decoys wrongly alerted | 9 of 14 | 2 of 14 | reported |

- [x] Gate 3 passed on synthetic data, as a **test run**: the four models are candidates (no one has approved them yet) and the policies are drafts
- [ ] Approve the four model versions in their cards (`docs/models/`), then rerun with approved models only
- [ ] Repeat on the IBM benchmark once its licence is checked (network detection only; the IBM data has no alerts or KYC)

**Phase 4 gate (Gate 4):** a planted change on a test source produces the correct proposal, end to end
(`amlengine watch gate`).

- [x] 27 of 27 checks passed: each of the 8 planted changes (a country added and removed, a monitoring-list
  change, a UN entry added, removed and amended, a new retention period in a publication, a publication that
  matches no policy) gives exactly the right proposal and nothing else; approvals become new versions and the
  next run uses them (a customer in the newly listed country fails HRC-01); the rejected change stays out;
  unchanged sources propose nothing; a broken page raises an alert; no check changes anything by itself;
  the audit chain is intact
- [ ] First `watch run --live`, to confirm the FATF page addresses and layouts (they move after each plenary)
- [ ] Replace the country lists entered from memory with approved proposals from the live sources

**Phase 5 gate (Gate 5):** each role can do its job on the dashboard, and only its job (`amlengine dashboard gate`).

- [x] 21 of 21 checks passed: signing in is required and a wrong password gets nothing; each of the four roles
  sees only its own screen and completes its tasks through the real sign-in (analyst decides and escalates,
  officer approves and rejects, auditor reads scores and exports evidence, data scientist retrains); 12
  cross-role attempts are refused; every action and sign-in is in the audit log and the chain is intact; no
  score or finding lacks reasons (3,248 items across every real run); Gates 2, 3 and 4 still pass
- [ ] Replace the demo sign-in with the bank's single sign-on, and the remaining items in `docs/bank_readiness.md`

Read the precision with care: in the synthetic data, ordinary customers never pay one another, so almost every structure the network detector finds is planted. In a bank, it would be much lower.

## What's here

| Path | What it is |
| --- | --- |
| `policies/` | The 12 AML policies, one YAML file each, every one tied to a FATF Recommendation |
| `profiles/fatf_baseline.yaml` | Country profile: FATF numbers, plus placeholders for what countries and banks set |
| `schema/data_model.yaml` | The data the engine checks: 7 tables, their fields, links, and derived features |
| `docs/policy_format.md` | How a policy file works, for reviewers |
| `docs/policy_catalogue.md` | Generated review pack: every policy in plain English with sign-off lines |
| `amlengine/` | Python package: policy checker, catalogue, data generator, rule engine, reports, audit log |
| `amlengine/ml/` | Phase 3: anomaly detection, network analysis, name matching, ranking, governance; ML flags are their own output type |
| `config/phase3.yaml` | Phase 3 settings in one place: time split, measurement rules, Gate 3 targets, every model setting |
| `amlengine/watcher/` | Phase 4: source fetching, readers, change detection, proposals, approval, Gate 4 |
| `config/watcher.yaml` | Watcher sources, fetch limits and how obligation sentences map to profile settings |
| `policies/drafts/` | Draft policies the watcher proposed and an officer accepted; not run until completed and moved |
| `watch/` | Watcher state: saved copies of each source, proposals, run reports, reference lists (not kept in version control; real lists name real people) |
| `amlengine/dashboard/` | Phase 5: the dashboard database, evidence connectors, role checks, sign-in and the Streamlit screens |
| `config/dashboard.yaml` | Dashboard settings: database URL, users file, roles and what each may see and do |
| `docs/bank_readiness.md` | What a bank deployment needs beyond the demo |
| `dashboard/` | Dashboard database, users file and evidence packs (not kept in version control) |
| `docs/models/` | A model card per model version, with its sign-off lines, plus `validation/` reports |
| `models/` | Saved model files (not kept in version control; each file's hash is in its card and the audit log) |
| `reports/<run>/` | Output of each assessment run: `report.md`, `findings.csv`, `results.json`, `evaluation.md` (not kept in version control) |
| `audit/audit_log.jsonl` | Tamper-evident log of every run and gate check (not kept in version control) |
| `tests/` | Tests, including independent checks that the labels match the data |
| `data/synthetic/` | Generated dataset (seed 42, kept in version control; regenerate any time). `labels/alert_truth.csv` holds the real answer behind each alert, kept out of `alerts.csv` |

## Commands

Set up once (needs Python 3.11+ and [uv](https://docs.astral.sh/uv/)):

```bash
uv venv -p 3.12 .venv && uv pip install -p .venv/bin/python -e ".[dev]"
```

```bash
.venv/bin/amlengine validate          # check all policy files
.venv/bin/amlengine catalogue         # regenerate docs/policy_catalogue.md
.venv/bin/amlengine generate --as-of 2026-11-28   # build data/synthetic/
.venv/bin/amlengine check-data        # check the dataset and labels
.venv/bin/amlengine assess --include-drafts   # run all policies (drafts included: a test run)
.venv/bin/amlengine evaluate          # phase 2 gate: compare the latest run with the planted labels
.venv/bin/amlengine audit-verify      # confirm the audit log hasn't been altered
.venv/bin/python -m pytest -q         # run the tests
```

Phase 3 (install the ML extra once: `uv pip install -p .venv/bin/python -e ".[dev,ml]"`; on macOS lightgbm may need `brew install libomp`):

```bash
.venv/bin/amlengine baseline                       # rules alone on the test window -> reports/baseline.json
.venv/bin/amlengine models build anomaly           # build a candidate version and validate it (also: network, names, ranking)
.venv/bin/amlengine models list                    # versions and whether each is approved
.venv/bin/amlengine models validate                # re-run every latest version on the test window
.venv/bin/amlengine assess --include-drafts --ml   # rules + approved models; refuses unapproved models
.venv/bin/amlengine assess --include-drafts --ml --include-candidate-models   # the same as a test run
.venv/bin/amlengine evaluate                       # phase 2 gate, and Gate 3 when the run used --ml
.venv/bin/amlengine models drift                   # population stability and alert volume: "review needed"?
.venv/bin/amlengine feedback AL00123 true_positive --note "confirmed"   # analyst decision, for retraining
.venv/bin/amlengine models retrain ranking         # a new candidate; the approved version stays in use
.venv/bin/amlengine benchmark-load --path HI-Small_Trans.csv           # IBM data, if you have a copy
```

Phase 4 (install the watcher extra once: `uv pip install -p .venv/bin/python -e ".[dev,watcher]"`):

```bash
.venv/bin/amlengine watch run --offline tests/fixtures/watcher/v1   # check local copies of the sources
.venv/bin/amlengine watch run --live            # fetch the official sources (robots.txt respected, rate limited)
.venv/bin/amlengine watch list                  # proposals waiting for a decision (--all for decided ones)
.venv/bin/amlengine watch show WP-0001          # old value, new value, source text, link, saved copy
.venv/bin/amlengine watch approve WP-0001 --by "A. Officer" --note "checked against the FATF statement"
.venv/bin/amlengine watch reject WP-0002 --by "A. Officer" --note "not adopted locally"
.venv/bin/amlengine watch gate                  # Gate 4, in a temporary folder; touches nothing real
```

Phase 5 (install the dashboard extra once: `uv pip install -p .venv/bin/python -e ".[dev,ml,watcher,dashboard]"`):

```bash
.venv/bin/amlengine dashboard load                         # copy new runs into the dashboard database
.venv/bin/amlengine dashboard users add "A. Analyst" analyst   # asks for a password (12+ characters)
.venv/bin/amlengine dashboard users list                   # roles: analyst, officer, auditor, data_scientist
.venv/bin/amlengine dashboard serve                        # http://localhost:8501 (this computer only)
.venv/bin/amlengine dashboard gate                         # Gate 5, in a temporary folder
```

## The synthetic dataset

`generate` builds about 650 customers, 750 accounts and 45,000 transactions over
90 days, plus alerts, cases, a fictitious sanctions list and record stores.
The background population passes every policy; problems are then planted on
fresh customers and listed in `labels/planted_cases.csv`:

- `record_ids`: the exact records each check should fail (or flag)
- `expected_outcome`: `fail`, `insufficient_evidence` (data missing), or `detect` (ML-only patterns)

IDs are shuffled so planted records can't be spotted by their number. Every
name, account number and sanctions entry is invented.

## How a run works

1. Load the dataset and check it against the data model.
2. Compute derived features (24-hour totals, structuring counts, pass-through ratios, days to decision or report).
3. Run each check of each selected policy over its table. Each record gets **pass**, **fail**, **insufficient evidence** or **not applicable**.
4. Write the report. Failures of `control` policies are **breaches**; failures of `detection` policies are **red flags** for investigation. Every finding carries the policy's message, the plain-English reasons, the fix and the evidence values.
5. Add an entry to the audit log with the hashes of every input file (data, policies, profile) and output file.

By default only signed-off (`active`) policies run. `--include-drafts` runs drafts too and stamps the report as a test.

## The ML layer (phase 3)

Rules decide pass or fail; ML only flags and ranks, and every score carries its reasons.

- **Time split.** Days 1-60 train, 61-75 validation, 76-90 test (`config/phase3.yaml`). Models learn from the
  past, thresholds are set on validation, results are reported on test. No random splits.
- **Measurement.** The unit is the customer: a suspicious customer is caught if an alert or flag lands on
  them inside the window. One alert per customer, per source, per day.
- **Anomaly detection.** Isolation Forest per segment on behaviour features (`amlengine/behaviour.py`,
  documented under `behaviour_features` in the data model); threshold from an alert budget.
- **Network analysis.** Time-ordered payment cycles, fan-in hubs fed by new or pass-through accounts, and
  clusters of linked new accounts; each flag lists the accounts in order.
- **Sanctions name matching.** Clean-up, a transliteration skeleton and fuzzy scoring against names and aliases,
  adjusted by date of birth and country; tuned for recall first. It never sets SAN-01's result.
- **Priority and ranking.** A transparent priority for every finding and flag; a LightGBM ranker trained on
  analyst decisions orders the queue, with SHAP reasons, using only what was known when each item was raised.
- **Governance.** Model cards, validation against agreed pass marks and the previous version, approval in the
  card, drift checks, analyst feedback and retraining that never replaces an approved model.

## The regulatory watcher (phase 4)

The watcher drafts; a compliance officer decides. Nothing it finds is live until `watch approve`.

1. **Fetch** each source in `config/watcher.yaml`: FATF call for action, FATF increased monitoring, the UN
   consolidated list (its official XML download) and FATF publications. Live runs fetch https only, respect
   robots.txt, wait between requests to a host, send a generic client name and cap the size.
2. **Compare** with the last good saved copy. Same hash: log "unchanged" and stop.
3. **Read** it. A page whose layout changed raises an alert (`watch run` exits 1); the copy is kept aside and
   never becomes the baseline.
4. **Propose** one change at a time, compared with what is live: country lists against the profile setting
   they feed, the UN list against the live reference list, publications against the last copy. Obligation
   sentences with numbers ("within 14 days", "at least five years") are matched to settings by fixed word
   patterns and units, with no language model. An obligation that matches nothing becomes a draft-new-policy
   proposal. The same change is never proposed twice, a rejected one is not proposed again, and a change the
   source drops is withdrawn.
5. **Decide.** Approving needs a named officer and a note, re-checks the proposal against what is live, and
   applies it as a new version: the profile gets a version number and a changelog entry (old file kept in
   `watch/history/`), a list gets a new version, a draft policy lands in `policies/drafts/`. Rejecting keeps the
   reason. Every check, alert, proposal and decision is in the audit log.

## The dashboard (phase 5)

One screen per role, as in the spec. The analyst's ranked queue is the main one.

| Role | Sees | Does |
| --- | --- | --- |
| Compliance analyst | Ranked queue; each item's reasons, rule findings, ML flags, customer profile, accounts, transactions | True or false positive, escalate, note |
| Compliance officer | Watcher proposals with source text and old and new values | Approve or reject, through the watcher's own checks |
| Auditor | Compliance score per policy and per FATF Recommendation, trend across runs, audit trail with chain check | Read only; exports an evidence pack (outputs, audit entries, hashes) |
| Data scientist | Model versions and why each may or may not be used, validation checks, analyst feedback volume, drift | Retrains, making a new candidate that still needs approval |

- **Checks in the service layer.** Every action is checked against the role's permissions in
  `config/dashboard.yaml`, not just hidden on screen, and written to the dashboard log and the audit log.
- **Feedback.** Decisions on scenario items are recorded as the decision on their alerts, which is what the
  ranking model retrains on. Decisions on rule and ML items are kept in the dashboard log.
- **Sign-in (demo).** A local, git-ignored users file with salted scrypt hashes. Five failed attempts lock a
  name for 15 minutes, and a session ends after 30 minutes idle. A bank replaces this with its single sign-on.
- **Personal data.** Names, dates of birth and account numbers are masked for roles without
  `sees_personal_data`, including customer names inside audit-log details.
- **Database.** SQLite for the demo. PostgreSQL by changing `database_url`, since the code uses SQLAlchemy Core.

## Approving a model

The model owner reads the version's card in `docs/models/` and its validation report, then sets
`status: approved`, `approved_by` and `approved_on` in the card's header. `assess --ml` refuses a version
whose card isn't approved, whose validation didn't pass, or whose hash doesn't match the model file.

## Assumptions still to confirm

- **Gate 3 target:** the same recall as rules alone with at least 30% fewer alerts, and at least 70% of the
  ML-only patterns rules miss (`gate` in `config/phase3.yaml`).
- **IBM licence:** the IBM data is used only if its licence allows a portfolio project.
- **Label source:** the ranking model learns from a synthetic alert history (analyst decisions about 5%
  wrong); a bank's real decisions would replace it.

- **Watcher, no language model:** obligation sentences are read by fixed text patterns. Whether a bank would
  allow a language model to help read regulations is still an open question in the spec.
- **Watcher, live sources:** the gate used invented local copies only. The first live run is to be agreed
  before it happens.

## Signing off a policy

The policy owner reads it in `docs/policy_catalogue.md`, then in the policy's
YAML file sets `review.reviewed_by`, `review.reviewed_on` and `status: active`.
`amlengine validate` refuses an active policy with no reviewer.

## Outside benchmark: IBM AML dataset

`amlengine benchmark-load --path <file>` reads a copy of IBM's *Transactions
for Anti Money Laundering* dataset (published on Kaggle) and maps it onto our
transaction schema, keeping its laundering label. The project never downloads
it, and every command skips it cleanly when the file isn't there.

**Licence: still to check.** We use the IBM data only if its licence allows a
portfolio project. Check the licence on the dataset's Kaggle page before using
or publishing any results on it.

## Known placeholders

- The FATF high-risk country list (`KP, IR, MM`) was entered from memory and
  the increased-monitoring list is empty; a first live watcher run proposes the
  current lists for an officer to approve.
- The watcher's FATF page addresses and section headings in `config/watcher.yaml`
  are to confirm on the first live run; the UN list address is the UN's official XML download.
- The test sources in `tests/fixtures/watcher/` are invented, not the real FATF or UN lists.
- Reporting deadline, KYC refresh cycles, structuring and pass-through settings
  are illustrative and marked `set_by: country` or `bank`.
