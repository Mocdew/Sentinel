# Sentinel web frontend

The new dashboard, built with [coss ui](https://coss.com/ui) (Base UI + Tailwind v4) on React + Vite, over the web
API in `amlengine/api` (Phase 6, `docs/web_frontend_spec.md`). The Streamlit dashboard is unchanged.

**Where Phase 6 stands:** sign-in and sessions (6.1), the Alert queue (6.2), Proposed changes (6.3) and
Compliance and audit (6.4) are live: decisions, approvals and evidence exports are saved and audited. Models still
reads the static snapshot below until step 6.5, and says so in the header.

## Run

Two processes in development; Vite forwards `/api` to the API, so the browser sees one origin.

```bash
pip install -e '.[api,dashboard]'      # once, from the repository root
amlengine api serve                    # http://127.0.0.1:8000/api
```

```bash
cd web
npm install
npm run dev                            # http://localhost:5173
```

To try it without touching the real records, start the API in demo mode instead. The first start copies the
database, audit log, data, FATF profile and policies into `dashboard/demo` (git-ignored) and loads invented
watcher proposals from the Gate 4 test pages; delete that folder to start over.

```bash
amlengine api serve --demo
```

Sign in with an account from `amlengine dashboard users add NAME ROLE`. The role comes from the account: someone
who needs two roles gets two accounts. Sessions end after `session_minutes` (config/dashboard.yaml) without
activity, on sign-out, or when the account is removed or changes role.

## Refresh the snapshot

`src/data/snapshot.json` is exported from the same service functions the Streamlit screens call, so its
shapes are what a future API would return.

```bash
.venv/bin/python web/scripts/export_snapshot.py \
  --fixture-proposals <folder of a Gate 4 run>   # optional: no live watcher state exists yet
```

## Layout

- `src/components/ui/` coss primitives, installed with `npx shadcn@latest init @coss/style`
- `src/components/app-shell.tsx` sidebar, role-filtered navigation, user menu
- `src/screens/` one file per role screen: queue, proposals, compliance, models
- `src/lib/api.ts` the API client (cookie session, `X-Sentinel` header on writes, errors as messages)
- `src/lib/session.ts` sign-in, sign-out and the current session (TanStack Query)
- `src/lib/snapshot.ts` snapshot types, mirroring `amlengine/dashboard/services.py` (goes in step 6.6)

## Design

The look follows `DESIGN.md`: the Pulse design system in `src/design-system/` (dark first, one chartreuse
accent, Geist), with the rosette `Seal` in `src/components/seal.tsx` kept as Sentinel's mark.

Agent skills used to build this live in `../.claude/skills/`: `coss` (from github.com/cosscom/ui, MIT) and
`frontend-design` (from github.com/anthropics/skills, Apache 2.0).
