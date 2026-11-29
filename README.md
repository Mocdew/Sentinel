# AML Policy Compliance Engine

Checks whether a bank's anti-money-laundering programme follows its own
policies, using the FATF Recommendations as the baseline. Spec:
[AML Policy Compliance Engine — Spec](https://claude.ai/artifact/QyQbjNsgm1NB1bbDxdZftT).

## Status: phase 2 (rules and reports) built

| Phase | What | State |
| --- | --- | --- |
| 1 | Policies, country profile, data model, synthetic data with planted cases | **Built; awaiting policy review** |
| 2 | Rule engine, reports, audit trail | **Built; gate passed on draft policies** |
| 3 | ML layer | Later |
| 4 | Regulatory watcher | Later |
| 5 | Dashboard and bank readiness | Later |

**Phase 1 gate:** policies reviewed, planted cases labelled.

- [x] Planted cases labelled: 46 labels covering all 12 policies plus 3 ML-only patterns; tests confirm every label matches the data exactly
- [ ] Policies reviewed: 0 of 12 signed off (see `docs/policy_catalogue.md`)

**Phase 2 gate:** every planted breach caught, every finding explained.

- [x] 45 of 45 planted breaches and data gaps caught, 0 missed, 0 unexpected findings, 0 findings without a reason (also checked on 3 more random datasets in the tests)
- [ ] Repeat on signed-off policies once phase 1 review is done

## What's here

| Path | What it is |
| --- | --- |
| `policies/` | The 12 AML policies, one YAML file each, every one tied to a FATF Recommendation |
| `profiles/fatf_baseline.yaml` | Country profile: FATF numbers, plus placeholders for what countries and banks set |
| `schema/data_model.yaml` | The data the engine checks: 7 tables, their fields, links, and derived features |
| `docs/policy_format.md` | How a policy file works, for reviewers |
| `docs/policy_catalogue.md` | Generated review pack: every policy in plain English with sign-off lines |
| `amlengine/` | Python package: policy checker, catalogue, data generator, rule engine, reports, audit log |
| `reports/<run>/` | Output of each assessment run: `report.md`, `findings.csv`, `results.json`, `evaluation.md` (not kept in version control) |
| `audit/audit_log.jsonl` | Tamper-evident log of every run and gate check (not kept in version control) |
| `tests/` | Tests, including independent checks that the labels match the data |
| `data/synthetic/` | Generated dataset (not kept in version control; regenerate any time) |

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
