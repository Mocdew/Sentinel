---
model: network
version: network-v1
sha256: ed8084bb3bd7b7d323158188847c8ce945eeb6f3661619c6fcc14cf886e4337e
validation: passed
status: candidate
approved_by: null
approved_on: null
notes: null
---

# Model card: network-v1

| | |
| --- | --- |
| Model | network |
| Version | network-v1 (file `network-v1-ed8084bb.joblib`) |
| Hash | `ed8084bb3bd7b7d323158188847c8ce945eeb6f3661619c6fcc14cf886e4337e` |
| Owner | Financial Crime Analytics |
| Status | candidate |
| Built on data as of | 2026-11-28 |

## Purpose

Find mule rings and circular flows in the payments between accounts.

## Data used

- Train window: none (not trained: settings only)
- Tuning window: see method
- Dataset file hashes: accounts.csv 8501b68571e1, alerts.csv 46569e780097, cases.csv e82a9c31fe26, customers.csv 92ad3c886e31, record_stores.csv 44d2802808bc, sanctions_entries.csv b0f06e9c7c67, transactions.csv d080472b62c5

## Method

Directed graph of accounts and completed payments. Time-ordered cycles (3-6 hops, amounts kept, back within N days), fan-in hubs fed by new, low-history or pass-through accounts, and clusters of new accounts with shared counterparties. Points-based score; one household scores lower.

## Settings

```yaml
cycles:
  min_hops: 3
  max_hops: 6
  max_days: 60
  hop_tolerance: 0.1
  total_tolerance: 0.25
  min_amount: 1000
hubs:
  window_days: 21
  min_feeders: 3
  new_account_days: 60
  low_history_txns: 10
  forward_hours: 72
  forward_share: 0.8
  payout_days: 14
  min_out_share: 0.8
clusters:
  new_account_days: 60
  min_size: 3
score:
  base: 0.6
  cycle_back_95: 0.1
  cycle_fast_30d: 0.1
  big_10k: 0.1
  hub_cross_border: 0.15
  hub_many_feeders_5: 0.1
  same_household: 0.3
  min_score: 0.6
```

## Test results

Validation on the held-out test window: **PASSED** (report: `validation/network-v1.md`).

| Check | Value | Pass mark | Result |
| --- | ---: | ---: | --- |
| recall on mule rings and circular flows | 0.987 | >= 0.7 | pass |
| decoys flagged | 0 | <= 2 | pass |

## Known limits

- In the synthetic data ordinary customers never pay each other, so almost every structure found is planted: precision there is far higher than it would be in a bank.
- Sees only accounts at this bank; rings that run through other banks show up as external counterparties.
- Thresholds are set by hand, not learned.

## Sign-off

The model owner reads this card and the validation report, then sets `status: approved`, `approved_by` and `approved_on` in the header above. Runs refuse a version whose card isn't approved, whose validation didn't pass, or whose hash doesn't match the model file. A new version never replaces an approved one until it is approved itself.
