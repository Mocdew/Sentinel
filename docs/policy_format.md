# How a policy file works

Each policy is one YAML file in `policies/`. It is written so a compliance
reviewer can read and sign it off without reading code.

## Fields

| Field | Meaning |
| --- | --- |
| `id` | Short unique ID, e.g. `CDD-01` |
| `title` | What the policy requires, in one line |
| `kind` | `control`: a failure is a breach of the bank's own policy. `detection`: a failure is a red flag that becomes an alert for review |
| `fatf` | FATF Recommendations the policy implements, e.g. `[R.10]` |
| `category` | Grouping used in reports |
| `severity` | `critical`, `high`, `medium` or `low` |
| `owner` | Team accountable for fixing failures |
| `status` | `draft` until reviewed, then `active`. Only active policies run in production |
| `version` | Goes up by one with every approved change |
| `description` | The requirement in plain English |
| `checks` | One or more automated checks (below) |
| `remediation` | What to do when a check fails |
| `review` | Who reviewed it, when, and any notes |

## Checks

A check says which records it looks at and what a compliant record looks like.

| Field | Meaning |
| --- | --- |
| `id` | Unique within the policy |
| `applies_to` | The table checked: `customers`, `accounts`, `transactions`, `alerts`, `cases`, `record_stores` |
| `scope` | Optional. Which records the check covers. Records outside the scope are "not applicable" |
| `rule` | What must be true for a record to pass |
| `fail_message` | Message shown on failure. `{field}` is replaced by the record's value |

## Writing conditions

A condition is either a single test or a combination of tests.

```yaml
{field: risk_rating, op: eq, value: high}          # single test
all: [condition, condition, ...]                    # every one must hold
any: [condition, condition, ...]                    # at least one must hold
not: condition                                      # must not hold
```

**Fields** are columns of the table being checked (see `schema/data_model.yaml`),
columns of a related record such as `customer.risk_rating` on an account, or
derived features such as `near_threshold_count_7d` that the engine computes.

**Values** can be:

- a fixed value: `value: high`, `value: [wire_in, wire_out]`
- a country profile setting: `value: $profile.cdd_occasional_threshold`
- another field on the same record: `value: {field: opened_date}`

**Operators**

| Operator | Passes when the field... |
| --- | --- |
| `eq`, `ne` | equals / does not equal the value |
| `gt`, `gte`, `lt`, `lte` | is greater than / at least / less than / at most the value |
| `in`, `not_in` | is / is not one of the listed values |
| `exists`, `missing` | has a value / is empty (no `value` needed) |
| `before`, `after`, `on_or_before`, `on_or_after` | is a date before / after the value date |
| `within_days`, `within_months` | is a date no more than N days / months before the assessment date |
| `older_than_days` | is a date more than N days before the assessment date |

## Missing evidence

If a field a check needs is empty, the record is reported as **insufficient
evidence**, never as a pass. Missing data is a finding in its own right.

Two exceptions and two combination rules make results exact:

- `exists` and `missing` test for emptiness itself, so an empty value gives a
  plain **fail** (or pass), not insufficient evidence.
- In `all`, any definite failure makes the record **fail**; otherwise any
  missing field makes it **insufficient evidence**.
- In `any`, any passing branch makes the record **pass**; otherwise any branch
  with a missing field makes it **insufficient evidence**; otherwise it **fails**.
- `not` cannot turn missing evidence into a pass: it stays insufficient evidence.
- In a `scope`, an empty field means the record is **out of scope** (not
  applicable). Example: a cash deposit has no counterparty country, so it is
  not a "transaction with a high-risk country". Required fields can't be empty
  (the dataset check enforces this), so this never hides missing data.

## Review and sign-off

A policy stays `status: draft` until its owner reviews it. To sign off, the
reviewer fills in `review.reviewed_by` and `review.reviewed_on` and sets
`status: active`. Run `amlengine catalogue` to produce a readable review pack
of all policies in `docs/policy_catalogue.md`.
