# Bank readiness

What Sentinel needs before it runs inside a bank on real data. The demo proves the
design on synthetic data; this list is what a deployment adds. Nothing here is built
yet unless it says so.

## 1. Sign-offs still open from phases 1 to 4

| Item | Who | Where |
| --- | --- | --- |
| Review and sign off the 12 policies | Each policy's compliance owner | `docs/policy_catalogue.md`, then `review` and `status: active` in each policy file |
| Rerun the Phase 2 gate on signed-off policies | Compliance | `amlengine assess` (without `--include-drafts`), then `amlengine evaluate` |
| Approve the four model versions | Model owners, after independent validation | The card header in `docs/models/` |
| Confirm the Gate 3 target (30% fewer alerts at the rules' recall) | Head of financial crime | `config/phase3.yaml` |
| Check the IBM dataset licence | Legal | The dataset's Kaggle page |
| Agree the first live watcher run | Compliance officer | `amlengine watch run --live` |
| Replace the country lists entered from memory | Compliance officer | Approve the live watcher's proposals |

## 2. Country profile

FATF leaves some numbers to national law (reporting deadline, cash threshold) and
some to the bank (KYC refresh, structuring and pass-through settings). Copy
`profiles/fatf_baseline.yaml`, set every value marked `set_by: country` or
`set_by: bank`, and point the engine at it with `--profile`. Add the national
regulator to `config/watcher.yaml` as a source.

## 3. Connecting to the bank's systems

The engine reads seven tables (`schema/data_model.yaml`). In a bank they come from:

| Table | Usual source | How |
| --- | --- | --- |
| customers | KYC / client onboarding | Nightly export, mapped to the data model |
| accounts | Core banking | Nightly export |
| transactions | Core banking, payments, cards | Daily export; wires need originator and beneficiary fields |
| alerts | Existing transaction monitoring | Export of alerts and decisions |
| cases | Case management | Export |
| sanctions_entries | Screening system, or the watcher's reference lists | Export, or `watch/lists/` |
| record_stores | Records management / IT asset register | Maintained by hand |

Start from file exports (`amlengine check-data` validates each delivery). The
dashboard reads customer evidence through a connector
(`amlengine/dashboard/connectors.py`); add one per system with the same four
methods, and name it in `config/dashboard.yaml`.

## 4. Infrastructure

- **Database:** set `database_url` in `config/dashboard.yaml` to PostgreSQL and install a
  driver (`psycopg[binary]`). The code is the same; SQLite is for the demo only.
- **Where it runs:** inside the bank's network. Real data never leaves it; no outside
  service is called except the watcher's official sources, through the bank's proxy.
- **Sign-in:** replace the local users file with the bank's single sign-on (the screens
  only need a name and a role), and map the bank's groups to the four roles.
- **Serving:** `amlengine dashboard serve` listens on localhost only. Put it behind the
  bank's reverse proxy with TLS; don't expose it directly.
- **Schedules:** nightly assessment run, `dashboard load` after each run, watcher checks
  daily (FATF lists change after each plenary, the UN list at any time), drift check weekly.
- **Audit log:** keep `audit/audit_log.jsonl` on write-once storage, back it up, and run
  `amlengine audit-verify` on a schedule. Keep it for at least the retention period (FATF R.11).

## 5. Data protection

- Personal data is masked for roles that don't need it (`sees_personal_data` in
  `config/dashboard.yaml`). Review the role list with the data protection officer.
- Evidence packs contain customer and account IDs, not names; store them as records.
- The watcher's UN list names real people; it stays in `watch/` and out of version control.

## 6. Model risk

- Independent validation of each model before approval, re-validation after each retrain
  (SR 11-7 style). The cards and validation reports in `docs/models/` are the starting file.
- The synthetic results are optimistic (the precision especially); measure again on the
  bank's own history before relying on any number.
- Retrain the ranking model on the bank's real analyst decisions; the synthetic alert
  history is a stand-in.

## 7. Open questions from the spec

- Which country profile to add first.
- Which systems hold the evidence, and how access is granted.
- Whether the bank allows a language model to help read regulations, and under what
  controls (the watcher uses fixed text patterns today).
- Whether the Streamlit tool is enough or a full web app is wanted later.
