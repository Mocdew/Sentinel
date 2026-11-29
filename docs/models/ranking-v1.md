---
model: ranking
version: ranking-v1
sha256: 23319911aff2fc44649c04f2f75441e4940892ce866ccb9ee7b5602fd8c827c8
validation: passed
status: candidate
approved_by: null
approved_on: null
notes: null
---

# Model card: ranking-v1

| | |
| --- | --- |
| Model | ranking |
| Version | ranking-v1 (file `ranking-v1-23319911.joblib`) |
| Hash | `23319911aff2fc44649c04f2f75441e4940892ce866ccb9ee7b5602fd8c827c8` |
| Owner | Financial Crime Analytics |
| Status | candidate |
| Built on data as of | 2026-11-28 |

## Purpose

Put the alerts, rule red flags and ML flags most likely to be real at the top of the analysts' queue.

## Data used

- Train window: 2026-08-30 to 2026-10-28
- Tuning window: 2026-10-29 to 2026-11-12
- Dataset file hashes: accounts.csv 8501b68571e1, alerts.csv 46569e780097, cases.csv e82a9c31fe26, customers.csv 92ad3c886e31, record_stores.csv 44d2802808bc, sanctions_entries.csv b0f06e9c7c67, transactions.csv d080472b62c5

## Method

LightGBM on the analysts' decisions in the train window, tuned and isotonic-calibrated on validation. Features: behaviour, anomaly score, network, name similarity, recent rule red flags and source, all known when the item was raised. Reasons: SHAP. Cut-off chosen on validation.

## Settings

```yaml
seed: 42
grid:
  num_leaves:
  - 7
  - 15
  n_estimators:
  - 150
  - 400
  learning_rate:
  - 0.03
  - 0.08
min_child_samples: 20
lookback_days: 30
reasons: 3
```

Queue cut-off: 0.9231; chosen settings: {'num_leaves': 15, 'n_estimators': 150, 'learning_rate': 0.03}

Uses: anomaly anomaly-v1, network network-v1, names names-v1

## Test results

Validation on the held-out test window: **PASSED** (report: `validation/ranking-v1.md`).

| Check | Value | Pass mark | Result |
| --- | ---: | ---: | --- |
| recall against rules alone | 2.444 | >= 1.0 | pass |
| alert reduction against rules alone | 0.510 | >= 0.3 | pass |

## Known limits

- Labels are analyst decisions, about 5% of which are wrong in the synthetic history.
- Learns from scenario alerts only; rule red flags and ML flags are scored by what their features share with those alerts.
- The anomaly model it uses was fitted on the whole train window (no labels involved).
- Trained and measured on synthetic data.

## Sign-off

The model owner reads this card and the validation report, then sets `status: approved`, `approved_by` and `approved_on` in the header above. Runs refuse a version whose card isn't approved, whose validation didn't pass, or whose hash doesn't match the model file. A new version never replaces an approved one until it is approved itself.
