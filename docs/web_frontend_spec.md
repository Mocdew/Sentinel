# Phase 6 spec: the web frontend on real data

Status: **built** (2026-12-13). Steps 6.1 to 6.6 on stacked branches `phase-6/api` to `phase-6/gate`; Gate 6 passed 12 of 12 (`amlengine api gate`), and the browser smoke test passed for all four roles (see Gate 6 below).

## Goal

Turn the clickable prototype in `web/` into the working frontend of Sentinel. Today it reads a static
snapshot, so decisions, approvals, exports and retrains only *look* like they happen. After Phase 6 every
screen reads live data, every action is saved and audited exactly as it is in the Streamlit dashboard, and
people sign in with a real account whose role decides what they see.

The look stays as it is (Pulse, `web/DESIGN.md`). The rules stay where they are: `amlengine/dashboard/services.py`
checks roles, masks personal data and writes the audit log. The new code is a thin layer over it, never a
second copy of the rules.

## Shape

```
browser ── web/ (React + Vite + coss, Pulse)
   │  same-origin fetch, /api/*
   ▼
amlengine/api/  (FastAPI)  ── sessions, JSON in/out, errors → HTTP codes
   │  plain function calls
   ▼
amlengine/dashboard/services.py + access.py   (unchanged rules, roles, masking, audit)
   │
   ▼
SQLite/Postgres read model · run folders · watcher state · models/ · audit_log.jsonl
```

- **New package** `amlengine/api/`: `app.py` (routes), `session.py` (sign-in, cookies), `deps.py` (settings,
  engine, connector, current user). Reuses `Settings.load`, `db.connect`, `connectors.make` the way
  `dashboard/app.py` does.
- **New optional dependency group** `api = ["fastapi>=0.115", "uvicorn>=0.30"]` in `pyproject.toml`.
- **New command** `amlengine api serve [--port 8000]`. In development Vite proxies `/api` to it, so the browser
  sees one origin. For a demo or a bank install, `amlengine api serve --web web/dist` also serves the built
  frontend: one process, one port.
- **Streamlit stays** until the web frontend covers everything it does (see "Open decisions").

## Sign-in and sessions

- `POST /api/session` with name + password calls `access.authenticate`. That already does scrypt checks,
  the 5-failures-in-15-minutes lockout, constant-time handling of unknown names, and audit entries.
- On success the server creates a random session id (kept server-side in a new `sessions` table: id, user,
  role, created, last_seen) and sets it as a cookie: `HttpOnly`, `SameSite=Strict`, `Secure` outside localhost.
  No token in local storage.
- Sessions end after `session_minutes` (config/dashboard.yaml, today 30) without activity, and on
  `DELETE /api/session` (sign out). Both are audited.
- Every write request must carry the header `X-Sentinel: 1`; with `SameSite=Strict` this blocks cross-site form
  posts.
- **The role comes from the account.** The prototype's "pick a role" on sign-in and "Switch role" in the user
  menu are removed. Someone who needs two roles gets two accounts, as in the Streamlit dashboard.

## API

Every route calls one service function and nothing else. `AccessDenied` → 403, `ActionError`/`ValueError` →
400 (404 when the message is "no item/run/proposal"), no session → 401. The body of an error is
`{"error": "<the service's own message>"}`, which the screen shows in its toast as is.

| Method & path | Service call | Role (from config) |
| --- | --- | --- |
| `POST /api/session` · `DELETE /api/session` · `GET /api/session` | `access.authenticate` | anyone / signed in |
| `GET /api/public` | `public_facts`: number of policies, profile version, whether any user exists | anyone |
| `GET /api/meta` | `meta`: this user's role, permissions, role titles, policy titles | signed in |
| `GET /api/queue/runs` | `queue_runs` | queue.view |
| `GET /api/queue/{run}?decided=&all=` | `queue` (+ customer name, see below) | queue.view |
| `GET /api/queue/{run}/{item}` | `item_detail` | queue.view |
| `POST /api/queue/{run}/{item}/actions` `{action, note}` | `act_on_item` | queue.decide |
| `GET /api/proposals?decided=` · `GET /api/proposals/{id}` | `proposals`, `proposal` | proposals.view |
| `POST /api/proposals/{id}/decision` `{approve, note}` | `decide_proposal` | proposals.decide |
| `GET /api/runs` | `runs_list` | compliance.view |
| `GET /api/runs/{run}/policies` · `/fatf` | `compliance_by_policy`, `compliance_by_fatf` | compliance.view |
| `GET /api/trend` | `trend` | compliance.view |
| `GET /api/audit?event=&limit=` | `audit_trail` | audit.view |
| `POST /api/runs/{run}/evidence` → zip download | `export_evidence` | evidence.export |
| `GET /api/models` · `GET /api/models/feedback` | `model_status`, `feedback_volume` | models.view |
| `POST /api/models/drift` | `drift_check` | models.view |
| `POST /api/models/{kind}/retrain` | `retrain` | models.retrain |

Two small additions to the service layer, both with tests:

1. **Customer names in the queue list.** The prototype shows names in the list, but `queue()` returns only
   customer ids. Add an optional `connector` argument that adds `customer_name`, masked by the same
   `sees_personal_data` rule as `item_detail`.
2. **`meta(s, user)`**: role titles, this user's permissions, and policy titles from the catalogue, so the
   frontend never hard-codes them.

## Frontend changes

- `src/lib/snapshot.ts` becomes `src/lib/types.ts` (types only) plus `src/lib/api.ts` (a typed `fetch` client
  that sends the cookie and `X-Sentinel`, and turns error bodies into messages).
- Data loading and refresh with **TanStack Query**: cached reads, a refetch after each action, and a 401 from
  any call returns to sign-in with "Your session ended. Sign in again."
- Each screen swaps `snapshot.*` for queries and its fake `setTimeout` toasts for real mutations. The toasts
  keep their wording but show the server's message (for example the "Fed back for retraining as the decision
  on …" line).
- Screens are shown from the user's permissions in `/api/meta`, not from a hard-coded role list.
- Sign-in page: name + password only. Its stats panel shows only what is safe before sign-in (number of
  policies, profile version); open-alert and model counts move inside.
- Loading states use the existing `skeleton`; empty states use `empty` with the command that fills them
  (for example "No run with a ranked queue yet. Run `amlengine assess --ml`, then `amlengine dashboard load`.").
- `web/scripts/export_snapshot.py` and `src/data/snapshot.json` are deleted at the end of the phase.

## Long-running actions

Retrain can take a minute or more; drift and evidence export take seconds. v1 keeps them as ordinary requests
with a loading toast and a 5-minute server timeout. If retrain proves too slow, a later step can move it to a
background job with a status endpoint. (Open decision 3.)

## Build steps

Stacked branches from `ui/redesign`, as in earlier phases, each with its tests:

| Step | Branch | What lands |
| --- | --- | --- |
| 6.1 | `phase-6/api` | `amlengine/api`, sessions table, sign-in/out, `/api/meta`, error mapping, `api serve`, Vite proxy |
| 6.2 | `phase-6/queue` | queue routes + names in list; Queue screen on live data |
| 6.3 | `phase-6/proposals` | proposal routes; Proposals screen on live data |
| 6.4 | `phase-6/auditor` | runs, compliance, trend, audit, evidence download; Compliance screen live |
| 6.5 | `phase-6/models` | model routes; Models screen live |
| 6.6 | `phase-6/gate` | serve built frontend, delete snapshot, README, Gate 6 |
| 6.7 | `phase-6/retire-streamlit` | Streamlit retired (decision 1); Gate 5 through the API; see below |

## Gate 6 (all must pass)

1. Every route refuses every role without the permission (403), and refuses no session (401).
2. Personal data is masked in the queue list, item detail and audit trail for roles without
   `sees_personal_data`, through the API, not only on screen.
3. Each write (decision, note, escalation, proposal decision, export, drift, retrain) adds exactly one dashboard
   action row and the matching audit entries; sign-in, sign-out and each session ending (expired, account
   changed) add one audit entry, as Streamlit's sign-in does. The chain stays intact.
4. A write without `X-Sentinel` is refused; an expired session is refused.
5. The lockout still holds after 5 bad passwords through the API.
6. The same action through Streamlit and through the API leaves the same rows (same service function).
7. `npm run build` passes with no type errors; a browser smoke test signs in as each role, does that role's
   main action, and sees it saved after a reload.

Gate 5 keeps passing unchanged.

**How it runs.** `amlengine api gate` covers checks 1 to 6, the build and serving half of check 7, and Gate 5, on a
generated world in a temporary folder (12 checks). Two choices there: the permission table is fixed in the gate
(`amlengine/api/gate.py`), so a role given more than its job fails as it does in Gate 5, and every route the app
serves must be in that table; masking is checked with a test reviewer role that reads the queue without personal
data, since no shipped role does. The browser half of check 7 is done by hand.

**Result, 2026-12-13.** 12 of 12. Building it found one real leak, now fixed in the service layer (so Streamlit is
fixed too): notes in an item's history were shown unmasked to roles without personal data. Browser smoke test on
the built screens served by `api serve` itself (one origin, demo copy, test accounts): the analyst marked a case
false positive with a note, the officer rejected a proposal with a reason (refused without one), the auditor
exported an evidence pack, the data scientist built `anomaly-v2` (16 s); each was still there after a reload, and
the real database, audit log, profile, models and cards were unchanged.

## Out of scope for Phase 6

Single sign-on, user management screens (stays `amlengine dashboard users`), a live watcher run, approving
model cards from the screen (cards are still signed in `docs/models/`), mobile layouts beyond what the
prototype already does.

## Step 6.7: retiring Streamlit

Built on `phase-6/retire-streamlit`. The web screens replace it; the rules it used stay, because the API calls the same
`amlengine/dashboard` services, database and audit log. Git history keeps the Streamlit code if it is ever wanted.

**Removed**
- `amlengine/dashboard/app.py` (the Streamlit screens) and the `streamlit` package from the `dashboard` extra.
- `amlengine dashboard serve`. For one release it stays as a command that prints "Retired: use
  `amlengine api serve`" and exits with an error, so old notes and scripts fail clearly rather than oddly.
- The five tests that drive Streamlit screens (`test_the_screen_*`, the sign-in screen tests). What they checked
  is already covered through the API (`tests/test_api_*.py`) or moves there.
- The `sentinel-dashboard` entry in `.claude/launch.json` (outside the repository).

**Kept, unchanged:** `dashboard load`, `dashboard users`, the services, the database, sign-in rules, lockout and
masking. The package keeps the name `amlengine/dashboard`: renaming it would touch every import for no gain.

**Gate 5 (the hard part).** Gate 5 drives its role checks through Streamlit, and Gate 6 requires it to keep
passing. Recommended: Gate 5 keeps its 21 checks and their meaning, but drives them through the API instead of
Streamlit. That means a real sign-in, a wrong password refused, each role offered only its own screen (from
`/api/meta`), and each role completing its tasks; the cross-role refusals, audit, reasons and earlier-gate
checks stay as they are. `amlengine dashboard gate` keeps working. The alternative, freezing Gate 5 at its
last pass and folding what is left into Gate 6, loses a gate that can still be rerun, so it is not recommended.

**Gate 6 changes.** Check 6 ("the same action through Streamlit and through the API leaves the same rows")
becomes "the same action through the service layer and through the API leaves the same rows", which is what it
proved anyway: both paths end in one service function. Still 12 checks; Gate 5 is still among them.

**Docs.** The README's dashboard sections describe the web screens; Gate 5's text says it runs through the API;
`docs/bank_readiness.md` drops its "Streamlit or a full web app" question; the web README stops calling Streamlit
"unchanged".

**Done when:** no `streamlit` import or dependency remains; Gates 5 and 6 pass; the full suite passes; the four-role
browser smoke test passes again.

## Open decisions for you

1. ~~Streamlit~~ **Decided 2026-12-13: retire it** (step 6.7, below).
2. ~~Proposals with no live watcher state~~ **Decided in 6.3: both.** Without a watcher run the officer sees an
   empty state naming `amlengine watch run --live`. `amlengine api serve --demo [DIR]` runs on a separate copy
   (database, audit log, data, profile, policies, watcher state; default DIR `dashboard/demo`) seeded from the
   Gate 4 fixtures, each proposal marked "fixture" and the header saying "Demo copy". Since 6.5 demo mode also
   copies the model versions and cards, so retraining there writes only to the copy.
3. **Retrain:** built in 6.5 as an ordinary request (the default here; a network candidate on the demo copy
   took a few seconds). Still yours to change to a background job if larger models prove too slow.
4. **Demo accounts:** today only one analyst account exists. Should I add a script that creates one account
   per role for local testing (passwords generated and written to a git-ignored file, never shown in chat)?
