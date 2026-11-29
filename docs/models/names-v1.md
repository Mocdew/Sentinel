---
model: names
version: names-v1
sha256: b21d78eae3784fe85609acd04dd3d97b7419a547dccc2ce87553021553843ca6
validation: passed
status: candidate
approved_by: null
approved_on: null
notes: null
---

# Model card: names-v1

| | |
| --- | --- |
| Model | names |
| Version | names-v1 (file `names-v1-b21d78ea.joblib`) |
| Hash | `b21d78eae3784fe85609acd04dd3d97b7419a547dccc2ce87553021553843ca6` |
| Owner | Sanctions Compliance |
| Status | candidate |
| Built on data as of | 2026-11-28 |

## Purpose

Find customers and wire parties whose names may be a sanctions list entry that screening let through.

## Data used

- Train window: none (not trained: settings only)
- Tuning window: see method
- Dataset file hashes: accounts.csv 8501b68571e1, alerts.csv 46569e780097, cases.csv e82a9c31fe26, customers.csv 92ad3c886e31, record_stores.csv 44d2802808bc, sanctions_entries.csv b0f06e9c7c67, transactions.csv d080472b62c5

## Method

Clean-up (case, accents, honorifics, legal suffixes) and a transliteration skeleton; best of Jaro-Winkler, token-sort, word-by-word and dropped-middle-name similarity against names and aliases; date of birth and country adjust the score. Threshold tuned for recall on every window but test.

## Settings

```yaml
target_recall: 0.95
tune_windows:
- train
- validation
safety_margin: 0.05
max_threshold: 0.92
min_candidate: 0.7
adjust:
  same_dob: 0.05
  different_dob: -0.25
  same_year_other_day: -0.1
  same_country: 0.02
  different_country: -0.05
```

Threshold: 0.9000

## Test results

Validation on the held-out test window: **PASSED** (report: `validation/names-v1.md`).

| Check | Value | Pass mark | Result |
| --- | ---: | ---: | --- |
| recall on sanctions name variants | 1.000 | >= 0.95 | pass |

## Known limits

- The sanctions list is fictitious; transliteration rules cover Latin-script variants only.
- Genuine namesakes with the same date of birth are still flagged: that is the price of recall.
- Date of birth and country weights are set by hand.

## Sign-off

The model owner reads this card and the validation report, then sets `status: approved`, `approved_by` and `approved_on` in the header above. Runs refuse a version whose card isn't approved, whose validation didn't pass, or whose hash doesn't match the model file. A new version never replaces an approved one until it is approved itself.
