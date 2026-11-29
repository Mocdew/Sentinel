# Phase 3 (ML layer): prompts, one per step

Paste one prompt into a fresh Claude Code session opened in
`/Users/mac/Documents/Policies/Sentinel`. Run them in order. Steps 3.2, 3.3 and
3.4 can run in parallel once 3.1 is merged.

Each prompt asks for a plan first and waits for your OK before any code.

Three choices are written in as **assumptions to confirm**:

- The ranking model's labels come from a synthetic alert history.
- The Gate 3 target is 30% fewer alerts at the rules' recall.
- The IBM dataset is used only if its licence allows it.

Change them in the prompts if you decide otherwise.

| Step | Prompt | Needs |
| --- | --- | --- |
| Before | Commit Phase 2 | — |
| 3.0a | Generator: more ML plants, decoys, alert history | Phase 2 committed |
| 3.0b | Baseline, gate definition, IBM loader | 3.0a |
| 3.1 | Behaviour features | 3.0b |
| 3.2 | Anomaly detection | 3.1 |
| 3.3 | Network analysis | 3.0a |
| 3.4 | Sanctions name matching | 3.0a |
| 3.5 | Prioritisation and alert ranking | 3.1–3.4 |
| 3.6 | Model governance and feedback loop | 3.5 |
| 3.7 | Gate 3 run | All |

---

## Before: commit Phase 2

```text
Repo: /Users/mac/Documents/Policies/Sentinel (git, remote github.com/Mocdew/Sentinel).
Venv: .venv (run tools as .venv/bin/...). Spec: https://claude.ai/artifact/QyQbjNsgm1NB1bbDxdZftT

Phase 2 (rule engine and reports) is built but not committed: engine.py,
features.py, report.py, audit.py, data.py, runner.py and evaluate.py are untracked,
and cli.py and .gitignore are modified.

1. Run the tests (.venv/bin/python -m pytest -q).
2. Run `.venv/bin/amlengine assess --include-drafts`, then `.venv/bin/amlengine evaluate`.
   The Phase 2 gate must report 45 of 45 caught, 0 unexpected, 0 unexplained.
3. Check that amlengine.egg-info/, reports/ and the audit log are git-ignored.
4. Show me the diff summary. Then create branch phase-2, commit, and wait for my OK
   before pushing.
5. Update README.md: Phase 2 built, gate passed on draft policies, with the Phase 1
   policy sign-off still open.

Commit messages must not include any Claude or AI co-author or attribution line.
```

---

## 3.0a: Generator, with more ML plants, decoys and an alert history

```text
Repo: /Users/mac/Documents/Policies/Sentinel. Venv: .venv.
Spec: https://claude.ai/artifact/QyQbjNsgm1NB1bbDxdZftT (see "Data plan" and
"Data science and ML layer").
Project: an AML policy compliance engine. Rules decide pass/fail, and ML only
flags and ranks.

We are starting Phase 3 (ML layer). The synthetic dataset is too thin for ML:
amlengine/generator.py (_plant_ml_patterns) plants only 3 ML-only cases (L037
mule ring, L038 circular flow, L039 sanctions name variant). alerts.csv has
only 76 alerts (12 suspicious, 54 not_suspicious, 10 pending).

Goal: extend the generator so Phase 3 models can be trained and measured.

1. Plant 20–30 varied instances of each suspicious pattern: mule rings (vary
   size, timing and amounts), circular flows (3–6 parties, varied lags), sanctions
   name variants (typos, transliteration, swapped word order, dropped middle
   names, aliases), plus extra structuring and pass-through cases. Use realistic
   variation, not copies.
2. Add decoys that look suspicious but are legitimate: payroll fan-out, a family
   sending money between its own accounts, seasonal cash businesses, a genuine
   namesake of a sanctioned person with a different date of birth or country.
   Label them as decoys so we can measure false positives.
3. Generate an alert history of about 1,500–2,000 alerts across the 90 days,
   each with an analyst decision (suspicious / not_suspicious). Decisions must
   follow the underlying truth with realistic analyst noise (about 5% wrong).
   Keep ~10 pending. Real alerts should be a minority (roughly 10–20%).
   ASSUMPTION TO CONFIRM: this synthetic history is the ranking model's training data.
4. Keep the existing 46 labels and the Phase 2 behaviour intact. Background
   customers must still pass every policy.
5. Extend labels/planted_cases.csv (and check-data) for the new plants and decoys.
   Add a column that says which time split each label falls in, or
   make the split derivable from dates.

Constraints:
- Start by reading README.md, schema/data_model.yaml, amlengine/generator.py and
  tests/test_generator.py. Propose a short plan (what changes, new label types,
  expected row counts) and wait for my OK before writing code.
- Use the same seed, so the output is reproducible. Generation stays under about a minute.
- All names and account numbers stay invented.
- Done when: tests pass; `amlengine check-data` passes; `amlengine assess
  --include-drafts` + `amlengine evaluate` still passes the Phase 2 gate (all
  rule-labelled breaches caught, 0 unexpected); new tests check every new
  label matches the data.
- Work on branch phase-3/data. Don't push. No Claude/AI attribution in commits.
```

---

## 3.0b: Rules-alone baseline, Gate 3 definition and IBM loader

```text
Repo: /Users/mac/Documents/Policies/Sentinel. Venv: .venv.
Spec: https://claude.ai/artifact/QyQbjNsgm1NB1bbDxdZftT (see "Success measures").
Rules decide pass/fail, and ML only flags and ranks.

The Phase 3 gate is "fewer alerts than rules alone at the same catch rate". We
need it measurable before building models.

1. Time split: define train / validation / test windows over the 90 days (for
   example days 1–60 / 61–75 / 76–90), configurable in one place. No random splits.
2. Rules-alone baseline: for the suspicious-activity labels (structuring,
   pass-through, mule ring, circular flow, name variant), compute on the test
   window the recall (share of suspicious entities alerted) and alerts per 1,000
   transactions, using the Phase 2 detection rules plus the existing alert scenarios.
   Write it to a baseline file the gate run can read.
3. Gate definition (ASSUMPTION TO CONFIRM): rules + ML pass if, at a recall at
   least equal to rules alone, they produce at least 30% fewer alerts per 1,000
   transactions, and they catch the ML-only patterns rules miss. Put the target in
   config, not in code.
4. Extend amlengine/evaluate.py with a metrics module (recall, precision, alerts
   per 1,000 transactions, precision-recall curve points) that later steps reuse.
5. IBM benchmark loader: a reader for IBM "Transactions for Anti Money
   Laundering" (Kaggle) mapping its columns onto our transaction schema, with
   its laundering label kept. Don't download it. Read from a path I give, and
   skip cleanly if the file is absent. ASSUMPTION TO CONFIRM: we use it only if
   its licence allows a portfolio project. Note the licence question in README.

Constraints:
- Read README.md, amlengine/evaluate.py, runner.py and the labels file first.
  Propose a plan and wait for my OK before coding.
- Add a CLI command (e.g. `amlengine baseline`) and tests with small hand-built
  fixtures where the expected metrics are worked out by hand.
- Done when: tests pass, the baseline file is produced on the synthetic data,
  and the Phase 2 gate still passes.
- Branch phase-3/baseline. Don't push. No Claude/AI attribution in commits.
```

---

## 3.1: Behaviour features

```text
Repo: /Users/mac/Documents/Policies/Sentinel. Venv: .venv.
Spec: https://claude.ai/artifact/QyQbjNsgm1NB1bbDxdZftT ("Customer behaviour features").
Rules decide pass/fail, and ML only flags and ranks.

Build the behaviour features every Phase 3 model will use. amlengine/features.py
already computes rule features (near_threshold, near_threshold_count_7d,
customer_total_24h, inflow_30d, max_pass_through_ratio_48h). Keep those unchanged.

1. Per customer and per account, as of a given date: rolling 7/30/90-day totals
   and counts (in, out, cash, cross-border); number of distinct counterparties;
   share of activity with FATF high-risk countries; account age; and deviation
   from the customer's own normal (e.g. this week vs. their prior 90-day weekly
   mean, as a z-score).
2. Produce a feature table (pandas DataFrame) keyed by entity and date, built
   only from data on or before that date. Add a test that fails if
   a feature uses data from after its date.
3. Document every new feature in schema/data_model.yaml under derived_features,
   in the same plain-English style as the existing ones.
4. Add scikit-learn, lightgbm, networkx, shap and rapidfuzz to pyproject.toml as
   an optional "ml" extra, so the Phase 2 install stays light.

Constraints:
- Read features.py, data.py, schema/data_model.yaml and the 3.0b split config
  first. Propose the feature list and wait for my OK before coding.
- Unit tests with hand-computed values for each feature on a tiny fixture.
- Building features for the full dataset should take under ~30 seconds.
- Done when: tests pass, Phase 2 gate still passes, features documented.
- Branch phase-3/features. Don't push. No Claude/AI attribution in commits.
```

---

## 3.2: Anomaly detection

```text
Repo: /Users/mac/Documents/Policies/Sentinel. Venv: .venv (install the "ml" extra).
Spec: https://claude.ai/artifact/QyQbjNsgm1NB1bbDxdZftT ("Anomaly detection").
Rules decide pass/fail, and ML only flags and ranks. Every score must carry its reasons.

Build unsupervised anomaly detection on the 3.1 behaviour features.

1. Isolation Forest, fitted separately for people and businesses, trained on the
   train window only.
2. For each scored entity: an anomaly score (0–1, higher = more unusual) and the
   top 3 features that drove it, written as a plain-English sentence ("cash in
   last 30 days is 6.2x this customer's usual level").
3. Write ML flags as a separate output type from rule findings. An anomaly flag
   never changes a policy result. Add flags to the run report in their own section.
4. Choose the flag threshold from an alert budget (e.g. top N per 1,000
   transactions) set in config.
5. Measure on the test window: recall on the suspicious labels, false positives
   on the 3.0a decoys, and alerts per 1,000 transactions, using the 3.0b metrics module.

Constraints:
- Read features.py (3.1 output), evaluate.py, report.py first. Propose a plan
  and wait for my OK before coding.
- Fixed random seed; the saved model file is versioned and its hash logged to
  the audit trail (audit.py).
- Done when: tests pass, metrics reported, every flag has a reason, Phase 2 gate
  still passes.
- Branch phase-3/anomaly. Don't push. No Claude/AI attribution in commits.
```

---

## 3.3: Network analysis

```text
Repo: /Users/mac/Documents/Policies/Sentinel. Venv: .venv (install the "ml" extra).
Spec: https://claude.ai/artifact/QyQbjNsgm1NB1bbDxdZftT ("Network analysis").
Rules decide pass/fail, and ML only flags and ranks. Every flag must carry its reasons.

Build transaction-graph detection for mule rings and circular flows (labels
L037, L038 and the 3.0a variants).

1. A directed NetworkX graph of accounts (nodes) and completed payments (edges
   with amount and time), including external counterparties as nodes.
2. Detectors:
   - Cycles in time order: money returns to its origin within N days through 3–6
     hops, each hop after the previous one, amounts roughly preserved.
   - Fan-in / fan-out hubs: many new or low-history accounts paying one account
     that then sends the total out (especially cross-border) within days.
   - Clusters of linked new accounts (shared counterparties, similar timing).
3. Each flag lists the accounts in order and explains the path in plain English
   ("A → B → C → A over 9 days, 48,000 in, 46,500 back").
4. Thresholds (hop limits, time windows, amount tolerance) in config. Make sure
   the payroll and family decoys from 3.0a are not flagged.
5. Measure recall on network labels and false positives on decoys, using the
   3.0b metrics module.

Constraints:
- Read data.py, the transactions schema and planted_cases.csv first. Propose a
  plan and wait for my OK before coding.
- Keep cycle search bounded so the full dataset runs in under ~1 minute.
- Network flags are their own output type; they never change a policy result.
- Done when: tests on small hand-built graphs pass; L037 and L038 are found;
  metrics reported; Phase 2 gate still passes.
- Branch phase-3/network. Don't push. No Claude/AI attribution in commits.
```

---

## 3.4: Sanctions name matching

```text
Repo: /Users/mac/Documents/Policies/Sentinel. Venv: .venv (install the "ml" extra).
Spec: https://claude.ai/artifact/QyQbjNsgm1NB1bbDxdZftT ("Sanctions name matching").
Rules decide pass/fail, and ML only flags and ranks.

Build fuzzy matching of customer and wire-party names against
sanctions_entries.csv (label L039 and the 3.0a name variants).

1. Name clean-up: case, accents, punctuation, honorifics, company suffixes
   (Ltd, LLC), word order, and transliteration variants.
2. Scoring: Jaro-Winkler and token-sort similarity (rapidfuzz), checked against
   each entry's aliases; date of birth and country raise or lower the score.
3. Output candidate matches: customer or party, entry, score and the reason
   ("one-letter difference in surname; same date of birth").
4. A match above the threshold opens an alert for a person to review. It never
   sets policy SAN-01's pass or fail, which stays with the rule. Missing a
   sanctioned person is critical, so tune the threshold for recall first. Report
   how many false matches that costs, including the genuine-namesake decoys.
5. Measure recall and false matches with the 3.0b metrics module.

Constraints:
- Read the SAN-01 policy file, the sanctions and customer schemas, and
  generator._variant first. Propose a plan and wait for my OK before coding.
- Unit tests for each clean-up rule and for known match and non-match pairs.
- Done when: L039 is found; recall on name variants ≥ 95% (assumption to
  confirm); metrics reported; Phase 2 gate still passes.
- Branch phase-3/names. Don't push. No Claude/AI attribution in commits.
```

---

## 3.5: Prioritisation and alert ranking

```text
Repo: /Users/mac/Documents/Policies/Sentinel. Venv: .venv (install the "ml" extra).
Spec: https://claude.ai/artifact/QyQbjNsgm1NB1bbDxdZftT ("Alert ranking", "Risk ranking",
"Feedback loop").
Rules decide pass/fail, and ML only flags and ranks.

Two parts.

A. Priority for every finding and flag: a transparent formula from policy
   severity, customer risk rating and anomaly score, so a missed sanctions screen
   on a high-risk customer goes to the top. Weights live in config. Show the
   breakdown next to each item.

B. Alert ranking model:
   1. Labels: analyst decisions from the 3.0a alert history (suspicious = 1).
      Exclude pending alerts.
   2. Features per alert: the customer's 3.1 behaviour features at alert time,
      anomaly score (3.2), network flags (3.3), name-match score (3.4), policy
      severity, alert scenario.
   3. LightGBM classifier, trained on train, tuned on validation, reported on
      test. Calibrate probabilities.
   4. SHAP top 3 reasons per alert in plain English.
   5. Produce the ranked queue: alerts sorted by likelihood of being real, each
      with its reasons. Pick the cut-off on validation, not on test.
   6. Compare with rules alone on the test window: alerts per 1,000 transactions
      at the baseline recall from 3.0b. If the IBM data is available, also report
      results on it.

Constraints:
- Read the 3.0b metrics module and baseline file, and the 3.1–3.4 outputs first.
  Propose a plan and wait for my OK before coding.
- No information from after the alert time in any feature (add a test).
- Fixed seeds; model file versioned and its hash logged in the audit trail.
- Done when: tests pass, ranked queue in the run report, every alert has reasons,
  comparison numbers reported, Phase 2 gate still passes.
- Branch phase-3/ranking. Don't push. No Claude/AI attribution in commits.
```

---

## 3.6: Model governance and feedback loop

```text
Repo: /Users/mac/Documents/Policies/Sentinel. Venv: .venv.
Spec: https://claude.ai/artifact/QyQbjNsgm1NB1bbDxdZftT ("Governance and model risk",
"Feedback loop").
Banks treat ML models as regulated risk (Fed SR 11-7 style model risk practice).

Make the Phase 3 models governable.

1. Model card per model (anomaly, network, name matching, ranking) in
   docs/models/: purpose, data used, method, settings, test results, known
   limits, owner, version. Generated from code and metrics where possible.
2. Validation report per model version: re-run on the held-out test window,
   compare with the previous version, and list pass/fail on agreed thresholds.
   A model is "approved" only after a person signs it off in its card, the same
   pattern as policy sign-off.
3. Drift check: population stability index on key features and alert volumes
   between training and the latest run; a shift past a threshold is reported as
   "review needed".
4. Feedback loop: a CLI command to record an analyst decision on an alert
   (true/false positive, note), appended to the alert history and the audit log,
   and a retrain command that builds a candidate model and its validation report
   but does not replace the approved model.
5. The run uses only approved model versions, and its report says which version ran.

Constraints:
- Read audit.py, the policy sign-off flow in README.md and the 3.2–3.5 code first.
  Propose a plan and wait for my OK before coding.
- Done when: tests pass, every model has a card and validation report, an
  unapproved model is refused by `assess`, drift and feedback commands work,
  audit-verify still passes.
- Branch phase-3/governance. Don't push. No Claude/AI attribution in commits.
```

---

## 3.7: Gate 3 run

```text
Repo: /Users/mac/Documents/Policies/Sentinel. Venv: .venv (install the "ml" extra).
Spec: https://claude.ai/artifact/QyQbjNsgm1NB1bbDxdZftT (Roadmap: Gate 3 = fewer
alerts than rules alone at the same catch rate).

Close Phase 3.

1. Wire all ML outputs into `amlengine assess` (behind a flag such as --ml), with
   rule findings and ML flags shown as separate sections of the report.
2. Extend `amlengine evaluate` with a Gate 3 section: rules alone vs. rules + ML
   on the test window — recall, precision, alerts per 1,000 transactions, ML-only
   patterns caught, decoys wrongly flagged — and a PASSED/FAILED verdict against
   the target in config (3.0b). Add the same table for the IBM data if available.
3. Confirm the Phase 2 gate still passes and audit-verify passes.
4. Update README.md (status table, new commands, Gate 3 result) and list any
   assumptions still unconfirmed (gate target, IBM licence, label source).

Constraints:
- Read README.md, evaluate.py, runner.py and the 3.0b–3.6 outputs first.
  Propose a plan and wait for my OK before coding.
- Report the gate result honestly: if it fails, say by how much and what limits it.
- Done when: tests pass and evaluation.md shows the Gate 3 verdict with numbers.
- Branch phase-3/gate. Don't push. No Claude/AI attribution in commits.
```
