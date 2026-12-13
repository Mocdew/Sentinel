# Deploying Sentinel on Vercel

Status: built 2026-12-13 on branch `deploy/vercel` (not committed). Deployed the same day to project `sentinel`:
https://sentinel-ashy-delta.vercel.app (public). Not connected to GitHub: deploys are manual. Replaces the earlier Postgres draft:
there is **no database to set up**.

## What it is

A demo of Sentinel (screens and API) at a Vercel URL, on the synthetic data and the model results you already have,
so people can try each role without your Mac running `amlengine api serve`.

## How it works

1. On your Mac, `amlengine api bundle` builds the screens and puts everything they read into one folder,
   `build/vercel` (about 21 MB, git-ignored):
   - the code, config, policies, FATF profile, schema and synthetic data
   - the model results (`reports/run-*`), the model versions and their cards
   - the built screens and the invented Gate 4 watcher pages
   - `index.py` (Vercel's entry point), `requirements.txt` (pinned to the versions on your Mac), `.python-version`
     (3.12) and `vercel.json` (region `fra1`, Frankfurt)

   Not in it: your real database, audit log, users file and analyst feedback.
2. You deploy that folder with the Vercel command-line tool (it needs your Vercel login):

       cd build/vercel
       npx vercel deploy --prod

   The first time, it asks which Vercel account and project to use and saves the link in `build/vercel/.vercel`.
   Rebuilding the bundle keeps that link.
3. When Vercel starts the app, it copies those files into temporary storage (`/tmp/sentinel`). It rebuilds the screens'
   working copy from the model results there, starts a new audit chain, and sets up the demo sign-ins. This is the
   same as `amlengine api serve --demo`, and takes about 2 seconds.

## What to expect

- The screens show exactly what the model and rule checks produced.
- What people do on the site (queue decisions, notes, proposal decisions, sign-ins, audit entries) lasts only until
  Vercel restarts the app. A restart may sign people out.
- Retraining is refused on the hosted copy with a message that it runs locally.
- Proposals are the invented Gate 4 ones, marked as such, as in demo mode.
- The session cookie is marked Secure over HTTPS.

## Protection (decision 1)

The demo sign-ins are listed on the sign-in page. Turn on **Vercel Authentication** (Project → Settings →
Deployment Protection) before sharing the link. Then only people on your Vercel team can open it.

## Updating

After a new assessment run or a code change, run `amlengine api bundle` again, then `npx vercel deploy --prod` in `build/vercel`.

## Checked

- A clean Python 3.12 setup with only `requirements.txt` installed: each role signs in, and the queue, item, note, proposals,
  decision, runs, policy and FATF views, audit trail, evidence export, models, feedback, drift and sign-out all work.
  Retrain is refused. The screens load in a browser.
- `tests/test_hosted.py`: the bundle's contents, that it leaves the real records out, that a rebuild keeps the Vercel link,
  and that start-up works. Full suite 289 tests pass. Gate 6 is 12/12.
- On Vercel: built in about 33 s; the screens, assets, security headers and API answer (the API refuses with 401 until someone signs in).

## Decisions (2026-12-13)

1. The demo sign-ins stay. Changed at the first deploy: the site is public, as an open demo (the production address isn't covered by Vercel Authentication on this project).
2. No database. The working copy is rebuilt from the model results on each start (replaces the Neon Postgres choice).
3. Region Frankfurt, `fra1`.
4. Retraining is local only. Proposal decisions on the host are part of the temporary demo.
