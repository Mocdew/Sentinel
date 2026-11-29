# AML Policy Compliance Engine

Checks whether a bank's anti-money-laundering programme follows its own
policies, using the FATF Recommendations as the baseline. Spec:
[AML Policy Compliance Engine — Spec](https://claude.ai/artifact/QyQbjNsgm1NB1bbDxdZftT).

## Status: phase 3 (ML layer) built

| Phase | What | State |
| --- | --- | --- |
| 1 | Policies, country profile, data model, synthetic data with planted cases | **Built; awaiting policy review** |
| 2 | Rule engine, reports, audit trail | **Built; gate passed on draft policies** |
| 3 | ML layer: anomaly, network, name matching, ranking, governance | **Built; Gate 3 passed as a test run (models not yet approved)** |
| 4 | Regulatory watcher | Later |
| 5 | Dashboard and bank readiness | Later |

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
  must be checked against the FATF site; the increased-monitoring list is empty
  until the phase 4 watcher fills it.
- Reporting deadline, KYC refresh cycles, structuring and pass-through settings
  are illustrative and marked `set_by: country` or `bank`.
