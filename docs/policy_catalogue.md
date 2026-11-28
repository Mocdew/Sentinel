# AML policy catalogue

Generated 2026-11-28 from `policies/` using the **FATF baseline** country profile.
This file is generated: edit the policy YAML files, then regenerate it with `amlengine catalogue`.

**Review status:** 0 of 12 policies reviewed. **Validation:** no problems found.

| ID | Policy | Kind | FATF | Severity | Owner | Status | Reviewed by |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [CDD-01](#cdd-01) | Customer identity verified before the account goes active | control | R.10 | critical | KYC Operations | draft | - |
| [CDD-02](#cdd-02) | Every active customer has a risk rating | control | R.1, R.10 | high | KYC Operations | draft | - |
| [CDD-03](#cdd-03) | Large one-off transactions trigger due diligence | control | R.10 | high | Branch Operations | draft | - |
| [CDD-04](#cdd-04) | KYC refreshed on schedule by risk level | control | R.10 | medium | KYC Operations | draft | - |
| [HRC-01](#hrc-01) | Enhanced checks for business linked to FATF high-risk countries | control | R.19 | high | Financial Crime Compliance | draft | - |
| [PEP-01](#pep-01) | Politically exposed persons get senior approval and enhanced checks | control | R.12 | high | Financial Crime Compliance | draft | - |
| [REC-01](#rec-01) | AML records kept for at least five years | control | R.11 | medium | Data Governance | draft | - |
| [SAN-01](#san-01) | Customers and wires screened against sanctions lists | control | R.6, R.7 | critical | Financial Crime Compliance | draft | - |
| [STR-01](#str-01) | Suspicious activity escalated and reported promptly | control | R.20, R.18 | critical | Financial Crime Compliance | draft | - |
| [TM-01](#tm-01) | Structuring: repeated cash deposits just under a threshold | detection | R.20 | high | Financial Crime Compliance | draft | - |
| [TM-02](#tm-02) | Pass-through: money moved straight out after it arrives | detection | R.20 | high | Financial Crime Compliance | draft | - |
| [WIR-01](#wir-01) | Cross-border wires carry full sender and recipient details | control | R.16 | high | Payments Operations | draft | - |

## CDD-01

**Customer identity verified before the account goes active**  
Control · FATF R.10 · critical severity · owner: KYC Operations · version 1 · draft

A customer's identity must be verified before their account becomes active. FATF allows verification to finish shortly after the relationship starts in limited cases; this policy takes the stricter line most banks adopt.

**Check `verified-before-activation`** on `accounts`: The account holder's identity was verified on or before the account opened.

Passes when:
- all of these hold:
    - `customer.id_verified_date` is recorded
    - `customer.id_verified_date` is on or before `opened_date`

On failure: *Account {account_id} opened {opened_date}; identity verified {customer.id_verified_date}*

**Remediation:** Restrict the account until identity is verified and find out how it was activated.

- [ ] Reviewed by: ________ · Date: ________ · Notes: 

## CDD-02

**Every active customer has a risk rating**  
Control · FATF R.1, R.10 · high severity · owner: KYC Operations · version 1 · draft

A risk-based approach needs every customer to carry a risk rating. The rating drives how often KYC is refreshed and whether enhanced checks apply.

**Check `risk-rating-assigned`** on `customers`: Active customers have a risk rating and the date it was set.

Applies to records where:
- `status` is active

Passes when:
- all of these hold:
    - `risk_rating` is recorded
    - `risk_rated_date` is recorded

On failure: *Customer {customer_id} has no risk rating*

**Remediation:** Run the customer risk assessment and record the rating.

- [ ] Reviewed by: ________ · Date: ________ · Notes: 

## CDD-03

**Large one-off transactions trigger due diligence**  
Control · FATF R.10 · high severity · owner: Branch Operations · version 1 · draft

Walk-in (occasional) customers must go through due diligence when a single transaction, or several that appear linked, reaches the FATF threshold. Linked transactions are approximated as the customer's total in 24 hours.

**Check `occasional-over-threshold-verified`** on `transactions`: Occasional customers at or over the threshold were verified no later than the transaction.

Applies to records where:
- all of these hold:
    - `customer.relationship_type` is occasional
    - `customer_total_24h` is at least 15,000 *(profile: cdd_occasional_threshold)*

Passes when:
- all of these hold:
    - `customer.id_verified_date` is recorded
    - `customer.id_verified_date` is on or before `timestamp`

On failure: *Occasional customer {customer_id} transacted {customer_total_24h} in 24h without verified identity*

**Remediation:** Complete due diligence on the customer and review the transactions.

- [ ] Reviewed by: ________ · Date: ________ · Notes: 

## HRC-01

**Enhanced checks for business linked to FATF high-risk countries**  
Control · FATF R.19 · high severity · owner: Financial Crime Compliance · version 1 · draft

Enhanced due diligence applies to customers based in, and transactions with, jurisdictions FATF has called on countries to act against. The list lives in the country profile and is kept current by the regulatory watcher.

**Check `high-risk-country-customers`** on `customers`: Customers based in a high-risk jurisdiction have completed enhanced due diligence.

Applies to records where:
- `country` is one of KP, IR, MM *(profile: high_risk_jurisdictions)*

Passes when:
- `edd_completed_date` is recorded

On failure: *Customer {customer_id} based in {country} has no enhanced due diligence*

**Check `high-risk-country-transactions`** on `transactions`: Transactions with a high-risk jurisdiction only happen after the customer's enhanced due diligence.

Applies to records where:
- `counterparty_country` is one of KP, IR, MM *(profile: high_risk_jurisdictions)*

Passes when:
- all of these hold:
    - `customer.edd_completed_date` is recorded
    - `customer.edd_completed_date` is on or before `timestamp`

On failure: *Transaction {transaction_id} with {counterparty_country}; customer EDD {customer.edd_completed_date}*

**Remediation:** Complete enhanced due diligence and review the customer's activity with the jurisdiction.

- [ ] Reviewed by: ________ · Date: ________ · Notes: 

## PEP-01

**Politically exposed persons get senior approval and enhanced checks**  
Control · FATF R.12 · high severity · owner: Financial Crime Compliance · version 1 · draft

For politically exposed persons, senior management must approve the relationship and enhanced due diligence (including source of wealth and funds) must be completed.

**Check `pep-approved-and-edd`** on `customers`: PEP customers have senior approval and completed enhanced due diligence.

Applies to records where:
- `is_pep` is true

Passes when:
- all of these hold:
    - `senior_approval_date` is recorded
    - `edd_completed_date` is recorded

On failure: *PEP customer {customer_id}: senior approval {senior_approval_date}, EDD {edd_completed_date}*

**Remediation:** Obtain senior management approval and complete enhanced due diligence, or exit the relationship.

- [ ] Reviewed by: ________ · Date: ________ · Notes: 

## CDD-04

**KYC refreshed on schedule by risk level**  
Control · FATF R.10 · medium severity · owner: KYC Operations · version 1 · draft

Ongoing due diligence: customer information is reviewed on a cycle that shortens as risk rises. Cycle lengths come from the country profile.

**Check `kyc-review-current`** on `customers`: Active account holders had a KYC review within the cycle for their risk level.

Applies to records where:
- all of these hold:
    - `relationship_type` is account_holder
    - `status` is active

Passes when:
- at least one of these holds:
    - all of these hold:
        - `risk_rating` is high
        - `last_kyc_review_date` is within the last 12 months *(profile: kyc_refresh_months.high)*
    - all of these hold:
        - `risk_rating` is medium
        - `last_kyc_review_date` is within the last 24 months *(profile: kyc_refresh_months.medium)*
    - all of these hold:
        - `risk_rating` is low
        - `last_kyc_review_date` is within the last 36 months *(profile: kyc_refresh_months.low)*

On failure: *Customer {customer_id} ({risk_rating} risk) last reviewed {last_kyc_review_date}*

**Remediation:** Schedule a KYC refresh and restrict new products until it is done.

- [ ] Reviewed by: ________ · Date: ________ · Notes: 

## WIR-01

**Cross-border wires carry full sender and recipient details**  
Control · FATF R.16 · high severity · owner: Payments Operations · version 1 · draft

Cross-border wires at or above the FATF threshold must carry the originator's name, account and address (or ID), and the beneficiary's name and account.

**Check `full-wire-information`** on `transactions`: Qualifying wires have all required originator and beneficiary fields.

Applies to records where:
- all of these hold:
    - `type` is one of wire_in, wire_out
    - `cross_border` is true
    - `amount` is at least 1,000 *(profile: wire_full_info_threshold)*

Passes when:
- all of these hold:
    - `originator_name` is recorded
    - `originator_account` is recorded
    - `originator_address_or_id` is recorded
    - `beneficiary_name` is recorded
    - `beneficiary_account` is recorded

On failure: *Wire {transaction_id} for {amount} is missing required sender or recipient details*

**Remediation:** Request the missing information from the counterparty bank; hold or reject if it is not provided.

- [ ] Reviewed by: ________ · Date: ________ · Notes: 

## REC-01

**AML records kept for at least five years**  
Control · FATF R.11 · medium severity · owner: Data Governance · version 1 · draft

Transaction records and customer due diligence records must be kept for at least the period in the country profile after the transaction or the end of the relationship.

**Check `retention-period`** on `record_stores`: Every system holding AML records keeps them at least the required number of years.

Passes when:
- `retention_years` is at least 5 *(profile: record_retention_years)*

On failure: *{system_name} keeps records for {retention_years} years*

**Remediation:** Extend the retention setting and confirm no records have already been deleted early.

- [ ] Reviewed by: ________ · Date: ________ · Notes: 

## STR-01

**Suspicious activity escalated and reported promptly**  
Control · FATF R.20, R.18 · critical severity · owner: Financial Crime Compliance · version 1 · draft

Alerts are decided within the agreed time, suspicious alerts become investigation cases, and suspicious transaction reports are filed within the deadline in the country profile.

**Check `alerts-decided-on-time`** on `alerts`: Every alert is decided within the review deadline.

Passes when:
- `days_to_decision` is at most 30 *(profile: alert_review_sla_days)*

On failure: *Alert {alert_id} took {days_to_decision} days to decide*

**Check `suspicious-alerts-escalated`** on `alerts`: Alerts judged suspicious are escalated to a case.

Applies to records where:
- `decision` is suspicious

Passes when:
- `case_id` is recorded

On failure: *Suspicious alert {alert_id} has no investigation case*

**Check `reports-filed-on-time`** on `cases`: Suspicious transaction reports are filed within the deadline after escalation.

Passes when:
- `days_to_report` is at most 30 *(profile: str_reporting_deadline_days)*

On failure: *Case {case_id}: {days_to_report} days since escalation, report filed {report_filed_date}*

**Remediation:** Clear the backlog, file overdue reports, and review staffing against alert volumes.

- [ ] Reviewed by: ________ · Date: ________ · Notes: 

## SAN-01

**Customers and wires screened against sanctions lists**  
Control · FATF R.6, R.7 · critical severity · owner: Financial Crime Compliance · version 1 · draft

Targeted financial sanctions must be applied without delay. The customer base is re-screened regularly, every wire is screened, and no payment with an unresolved or confirmed match is released.

**Check `customers-rescreened`** on `customers`: Active customers were screened within the re-screening period.

Applies to records where:
- `status` is active

Passes when:
- `last_sanctions_screen_date` is within the last 7 days *(profile: customer_rescreen_days)*

On failure: *Customer {customer_id} last screened {last_sanctions_screen_date}*

**Check `wires-screened`** on `transactions`: Every wire was screened; potential matches were cleared and true matches blocked.

Applies to records where:
- `type` is one of wire_in, wire_out

Passes when:
- at least one of these holds:
    - `screening_status` is one of clear, false_positive_cleared
    - all of these hold:
        - `screening_status` is true_match_blocked
        - `status` is blocked

On failure: *Wire {transaction_id} screening status {screening_status}, payment {status}*

**Remediation:** Hold affected payments, complete screening, and investigate the control gap.

- [ ] Reviewed by: ________ · Date: ________ · Notes: 

## TM-01

**Structuring: repeated cash deposits just under a threshold**  
Detection · FATF R.20 · high severity · owner: Financial Crime Compliance · version 1 · draft

Red flag: a customer making several cash deposits just under a reporting threshold within a short window may be splitting cash to avoid reporting. A failure here is an alert for review, not proof of wrongdoing.

**Check `near-threshold-deposits`** on `transactions`: Customers do not make more near-threshold cash deposits in the window than the profile allows.

Applies to records where:
- `near_threshold` is true

Passes when:
- `near_threshold_count_7d` is at most 2 *(profile: structuring.max_near_threshold_count)*

On failure: *Cash deposit {transaction_id} of {amount} brings customer {customer_id} to {near_threshold_count_7d} near-threshold deposits in 7 days*

**Remediation:** Raise an alert for AML investigation; consider a suspicious transaction report.

- [ ] Reviewed by: ________ · Date: ________ · Notes: 

## TM-02

**Pass-through: money moved straight out after it arrives**  
Detection · FATF R.20 · high severity · owner: Financial Crime Compliance · version 1 · draft

Red flag: an account that sends out nearly everything it receives within a day or two may be a pass-through or mule account. A failure here is an alert for review, not proof of wrongdoing.

**Check `inflows-not-passed-through`** on `accounts`: Open accounts with meaningful inflows do not send most of an inflow straight back out.

Applies to records where:
- all of these hold:
    - `status` is not closed
    - `inflow_30d` is at least 5,000 *(profile: pass_through.min_inflow_30d)*

Passes when:
- `max_pass_through_ratio_48h` is less than 0.9 *(profile: pass_through.max_out_ratio)*

On failure: *Account {account_id} sent out {max_pass_through_ratio_48h} of an inflow within 48 hours*

**Remediation:** Raise an alert for AML investigation; review the account's counterparties.

- [ ] Reviewed by: ________ · Date: ________ · Notes: 

## Country profile values

Profile `fatf-baseline`. Settings marked *country* or *bank* are placeholders to replace for a real jurisdiction.

| Setting | Value | Set by | Reference |
| --- | --- | --- | --- |
| `cdd_occasional_threshold` | 15,000 USD | FATF | R.10 - occasional transactions above USD/EUR 15,000 (single or linked) |
| `wire_full_info_threshold` | 1,000 USD | FATF | R.16 / INR.16 - cross-border wires of USD/EUR 1,000 or more carry full originator and beneficiary information |
| `record_retention_years` | 5 years | FATF | R.11 - records kept for at least five years |
| `high_risk_jurisdictions` | KP, IR, MM | FATF | R.19 - High-Risk Jurisdictions subject to a Call for Action |
| `increased_monitoring_jurisdictions` | (empty list) | FATF | R.19 - Jurisdictions under Increased Monitoring |
| `sanctions_lists` | SYNTHETIC-UN | FATF | R.6, R.7 - targeted financial sanctions (UN Security Council lists) |
| `customer_rescreen_days` | 7 days | bank | R.6 - screening without delay; re-screen the customer base after list updates |
| `str_reporting_deadline_days` | 30 days | country | R.20 - report suspicious transactions promptly |
| `alert_review_sla_days` | 30 days | bank | R.18 - internal controls; alerts must be decided within an agreed time |
| `kyc_refresh_months` | high: 12; medium: 24; low: 36 | bank | R.10 - ongoing due diligence, more frequent for higher risk |
| `structuring` | reference_threshold: 10,000; band_low_pct: 0.8; window_days: 7; max_near_threshold_count: 2 | country | R.20 red-flag indicator - splitting cash to avoid reporting |
| `pass_through` | window_hours: 48; min_inflow_30d: 5,000; min_single_inflow: 1,000; max_out_ratio: 0.9 | bank | R.20 red-flag indicator - funds moved straight through an account |
| `cash_reporting_threshold` | not used | country | Not a FATF requirement - optional national add-on (e.g. currency transaction reports) |
