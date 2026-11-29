---
model: anomaly
version: anomaly-v1
sha256: 5f56e72afd64c25cb63473b5ecb0dedf8a68007e79d2adabc8af3f1e4467330d
validation: passed
status: candidate
approved_by: null
approved_on: null
notes: null
---

# Model card: anomaly-v1

| | |
| --- | --- |
| Model | anomaly |
| Version | anomaly-v1 (file `anomaly-v1-5f56e72a.joblib`) |
| Hash | `5f56e72afd64c25cb63473b5ecb0dedf8a68007e79d2adabc8af3f1e4467330d` |
| Owner | Financial Crime Analytics |
| Status | candidate |
| Built on data as of | 2026-11-28 |

## Purpose

Flag customers whose recent behaviour is unusual for people or businesses like them.

## Data used

- Train window: 2026-08-30 to 2026-10-28
- Tuning window: 2026-10-29 to 2026-11-12
- Dataset file hashes: accounts.csv 8501b68571e1, alerts.csv 46569e780097, cases.csv e82a9c31fe26, customers.csv 92ad3c886e31, record_stores.csv 44d2802808bc, sanctions_entries.csv b0f06e9c7c67, transactions.csv d080472b62c5

## Method

Isolation Forest, one per segment (people, businesses), on behaviour features from the train window. The score is the share of training customer-days that look less unusual. The flag threshold is set on the validation window from an alert budget. Reasons: SHAP, top three feature families.

## Settings

```yaml
seed: 42
n_estimators: 200
max_samples: 256
segments:
- individual
- business
alert_budget_per_1000_txns: 2.0
dedupe_days: 7
reasons: 3
features:
- in_amount_30d
- out_amount_30d
- in_count_30d
- out_count_30d
- cash_deposit_amount_30d
- cash_withdrawal_amount_30d
- cross_border_amount_30d
- in_counterparties_30d
- out_counterparties_30d
- high_risk_amount_share_30d
- in_amount_7d_z
- out_amount_7d_z
- count_7d_z
- customer_age_days
- newest_account_age_days
```

Threshold: 0.9956

## Test results

Validation on the held-out test window: **PASSED** (report: `validation/anomaly-v1.md`).

| Check | Value | Pass mark | Result |
| --- | ---: | ---: | --- |
| precision | 0.808 | >= 0.3 | pass |
| alerts per 1,000 transactions | 1.369 | <= 3.0 | pass |

## Known limits

- Unusual is not the same as suspicious: most flags will be legitimate changes in behaviour.
- Isolation Forest only isolates what its trees split on; a compact feature set is used for that reason.
- Trained and measured on synthetic data; real behaviour is noisier.

## Sign-off

The model owner reads this card and the validation report, then sets `status: approved`, `approved_by` and `approved_on` in the header above. Runs refuse a version whose card isn't approved, whose validation didn't pass, or whose hash doesn't match the model file. A new version never replaces an approved one until it is approved itself.
