# Sentinel web frontend

The new dashboard, built with [coss ui](https://coss.com/ui) (Base UI + Tailwind v4) on React + Vite, over the web
API in `amlengine/api` (Phase 6, `docs/web_frontend_spec.md`). It replaced the Streamlit dashboard (retired in step 6.7).

Every screen reads live data, and every decision, approval, export, drift check and retrain is saved and audited
through the service functions in `amlengine/dashboard/services.py`. Gate 6 (`amlengine api gate`) checks it.

## Run

Build the screens once and the API serves them: one process, one origin.

```bash
pip install -e '.[api,dashboard]'      # once, from the repository root
cd web && npm install && npm run build && cd ..
amlengine api serve                    # http://127.0.0.1:8000
```

In development, run the API and Vite side by side; Vite forwards `/api` to the API and reloads on every change.

```bash
amlengine api serve --no-web           # http://127.0.0.1:8000/api
```

```bash
cd web
npm run dev                            # http://localhost:5173
```

To try it without touching the real records, start the API in demo mode instead. The first start copies the
database, audit log, data, FATF profile, policies, models and model cards into `dashboard/demo` (git-ignored) and loads invented
watcher proposals from the Gate 4 test pages; delete that folder to start over.

```bash
amlengine api serve --demo
```

Sign in with an account from `amlengine dashboard users add NAME ROLE`. The role comes from the account: someone
who needs two roles gets two accounts. Sessions end after `session_minutes` (config/dashboard.yaml) without
activity, on sign-out, or when the account is removed or changes role.

## Layout

- `src/components/ui/` coss primitives, installed with `npx shadcn@latest init @coss/style`
- `src/components/app-shell.tsx` sidebar, role-filtered navigation, user menu
- `src/screens/` one file per role screen: queue, proposals, compliance, models
- `src/lib/api.ts` the API client (cookie session, `X-Sentinel` header on writes, errors as messages)
- `src/lib/session.ts` sign-in, sign-out and the current session (TanStack Query)
- `src/lib/types.ts` the shapes the API returns, mirroring `amlengine/dashboard/services.py`
- `public/theme-init.js` sets the theme before first paint (a file, so the page's CSP can refuse inline scripts)

## Design

The look follows `DESIGN.md`: the Pulse design system in `src/design-system/` (dark first, one chartreuse
accent, Geist), with the rosette `Seal` in `src/components/seal.tsx` kept as Sentinel's mark.

Agent skills used to build this live in `../.claude/skills/`: `coss` (from github.com/cosscom/ui, MIT) and
`frontend-design` (from github.com/anthropics/skills, Apache 2.0).
