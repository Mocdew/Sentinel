# Sentinel web prototype

A clickable redesign of the dashboard, built with [coss ui](https://coss.com/ui) (Base UI + Tailwind v4) on React + Vite.
It reads a static snapshot, not the database: decisions, approvals, exports and retrains show what would
happen but save nothing. The Streamlit dashboard is unchanged.

## Run

```bash
cd web
npm install
npm run dev        # http://localhost:5173
```

Sign in with any name and pick a role. "Switch role" in the user menu jumps between the four screens.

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
- `src/lib/snapshot.ts` snapshot types, mirroring `amlengine/dashboard/services.py`

## Design

The look follows `DESIGN.md`: a security-printing theme (bond paper, intaglio green, seal red, Archivo set wide
for headings), drawn with the `frontend-design` skill. `src/components/seal.tsx` holds the two signature pieces:
the guilloche `Seal`, generated per record, and the `Stamp` that presses onto a decision.

Agent skills used to build this live in `../.claude/skills/`: `coss` (from github.com/cosscom/ui, MIT) and
`frontend-design` (from github.com/anthropics/skills, Apache 2.0).
