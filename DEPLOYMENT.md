# Deployment

How this is actually hosted, and how to change it later. Written as a
living reference — pick up here after a context reset rather than
re-deriving any of this.

## Current status: live, on a free-tier bridge stack (2026-09-07)

This is deliberately **not** the long-term platform choice — see
"The Azure question" below. It's a $0/month setup meant to carry this
project through the next 2-3 months (before real participants/scheduling
are live), proven out end-to-end rather than left as an unexecuted plan.

- **Frontend**: Vercel — https://wwrt-test.vercel.app (the older
  `lr-automation-krishnasharma1910s-projects.vercel.app` alias returns
  410 Gone since 2026-11)
- **Backend**: Render (free web service, Oregon) — https://lr-automation-api.onrender.com
- **Database**: Neon (free tier) — migrated from the old local Postgres
  install via `pg_dump`/`pg_restore`, verified row-for-row identical
  (857 participants, 712 active, 21,153 attendance records, 6 users, all
  matching exactly) before the local database was left alone as a backup.

> ### There are TWO databases. Read this before running a migration.
>
> The local `.env` still points `DATABASE_URL` at the **old local
> Postgres** (`localhost:5432/lr_automation`). Neon is used only by the
> deployed Render backend, via Render's own environment variable.
>
> So: running the app locally, and running `pytest`, both hit
> **localhost — not Neon**. That is fine and arguably desirable (tests
> write real rows, and they should not write them into production), but
> it has one sharp edge:
>
> **`alembic upgrade head` run locally applies to localhost only.** Neon
> does not get the migration, and nothing warns you — the command
> succeeds and reports the new revision, just against the wrong
> database. This has already caused one silently-wrong "migration
> applied" claim. After migrating locally, apply the same migration to
> Neon separately (via the Neon console/API, or by pointing
> `DATABASE_URL` at the direct Neon string for that one command) and
> confirm with `SELECT version_num FROM alembic_version` on Neon itself.
>
> The same split explains why the Accounts page shows different logins
> locally and in production: they are genuinely different user tables.
> Real accounts created in the deployed app exist only on Neon.

### Checklist: shipping a change with a migration in it

This has been re-derived from first principles more than once instead
of just being followed - now a checklist, not a thing to reason through
again each round:

1. Write the migration, run `alembic upgrade head` / `downgrade -1` /
   `upgrade head` locally to prove it round-trips (against localhost,
   per the box above - this is a syntax/logic check, not a deploy).
2. Apply the **same** migration to Neon production, and confirm with
   `SELECT version_num FROM alembic_version` on Neon itself - not
   inferred from step 1 succeeding.
3. **Only then** `git push` to `main`. Render auto-deploys from `main`,
   so a push before step 2 puts already-deployed code in front of a
   schema it doesn't have yet - fine if truly nothing queries the new
   shape yet, a real outage if anything does.
4. **Every migration goes to BOTH databases, in the same sitting. No
   exceptions, no "if it needs it":**

   | Environment | Render service | Neon branch | Database |
   |---|---|---|---|
   | Production | `lr-automation-api` | `production` | `neondb` |
   | Staging | `lr-automation-send-engine-staging` | `send-engine-staging` (`br-quiet-frog-aetktgpr`) | `lr_send_engine_staging` (**not** that branch's unused `neondb`) |

   Confirm each with `SELECT current_database(), version_num FROM
   alembic_version` on that database itself, and compare against
   `alembic heads` - not against `/health`, which only compares the
   database with whatever code is *already running* there. A staging
   service still running old code reports `ok` against an old
   database, so the gap stays invisible until its next deploy.

   Skipping this step caused the false "staging schema was wiped"
   alarm on 2026-09-16, the `roster_order` 500 on 2026-09-21, and on
   2026-11-24 a staging outage: `a3c9e1f7b2d4` (attendance
   corrections, shipped 2026-10-13) reached production but not
   staging, and staging only went `schema_drift` six weeks later,
   when a Manual Deploy finally brought it up to the code.
5. **A destructive migration is split across two deploys.** Old code
   keeps serving while a migration runs - you migrate before pushing,
   and Render keeps the previous version live until the new one is
   healthy - so a migration must never remove or rename anything the
   currently-running code still uses. Instead:
   1. **Add.** Migrate in the new shape alongside the old one (a new
      column/table, both populated), then deploy code that uses only
      the new shape.
   2. **Remove.** Once that deploy is live on both services, a second
      migration drops the old column/table, in its own deploy.

   Drops, renames, type changes that the old code would read wrongly,
   and data rewrites all count. A migration that only adds is safe in a
   single deploy.

This checklist was written after the third such incident and didn't
prevent the fourth (2026-09-21: `roster_order` shipped to production
but not `send-engine-staging`, caught only when Stream B's first write
against staging 500'd). A process step that's easy to skip under any
kind of pressure isn't a real guardrail, so `lr/db/schema_check.py` now
enforces it in code: every backend process compares its own database's
`alembic_version` against its own deployed code's migration head at
startup, and a request-blocking middleware (`lr/api/app.py`) returns
`503` for every route - `/health` included - for as long as they
disagree. Two things worth knowing about it before it surprises you:

- **The whole service goes down, not just the affected write path.**
  The `roster_order` incident only broke queries that happened to touch
  that column; this check has no way to know which parts of the app a
  given drifted column/table actually affects, so it refuses
  everything rather than guess. Worse availability during a drift
  window, in exchange for a drifted environment never again silently
  serving broken partial functionality until someone happens to hit
  it - given four incidents of the second kind and zero of the first,
  that trade is accepted. The fix is always just running the missing
  migration (see the checklist above) - never a redeploy, since the
  process doesn't crash, it just refuses to serve until the schema
  underneath it catches up.
- **A drifted staging will look like a slow failure to Power Automate,
  not an immediate one.** A flow's default retry policy retries 5xx
  responses, so a `503` from this check reads as several minutes of
  retries timing out before the flow itself reports failure - the
  Render logs show the real `503` immediately, well before that. Check
  logs first, not the flow's own status, when a run looks stuck rather
  than cleanly failed.
- **DB-ahead-of-code is deliberately NOT drift.** The checklist above
  has you migrate before you push, which means there's a sanctioned
  window where the database is one migration ahead of whichever code
  is still running against it. The check only fails on DB-*behind*-
  code - see the module docstring in `lr/db/schema_check.py` for why
  that distinction needed the migration graph's ancestor chain, not a
  plain equality check.

- **An unreachable database is a different 503.** If the check can't
  connect to the database at all, the 503 body says
  `"status": "database_unreachable"` - not `"schema_drift"`, and
  never "never migrated". That's a connection problem (compute
  down, wrong `DATABASE_URL`), not a missing migration, and the
  service recovers on its own once the database answers. The check
  gives up connecting after `SCHEMA_CHECK_CONNECT_TIMEOUT_SECONDS`
  (default 5, optional) rather than hanging; the full driver error
  is in the Render log, not in the response.

**Emergency override**: `SKIP_SCHEMA_DRIFT_CHECK=true` in a service's
own environment lets it boot and serve against a known-mismatched
database anyway - read per request, so flipping it takes effect
without a redeploy. For deliberate, known-safe situations only.

### Build Commands: migrations enforced at deploy time (2026-11-30)

Step 4 above was skipped five times, so the deploy itself now enforces
it. Both run as Render **Build Commands**: Pre-Deploy Commands need a
paid instance and both services are free tier. A failed build fails the
deploy, and Render keeps the previous version serving.

| Service | Build Command | What it does |
|---|---|---|
| `lr-automation-send-engine-staging` | `pip install -r requirements.txt && alembic upgrade head && python -m lr.db.schema_gate` | Migrates its own database, then confirms it reached the head |
| `lr-automation-api` (production) | `pip install -r requirements.txt && python -m lr.db.schema_gate` | **Checks only, never migrates** |

- **Production still has to be migrated by hand, before the push**
  (checklist steps 2-3). The gate (`lr/db/schema_gate.py`) only refuses
  a deploy whose database is behind the code, has never been migrated,
  or can't be reached. A database *ahead* of the code passes - that's
  the migrate-then-push window. Staging migrates itself.
- **Each build only touches its own database.** Both commands use the
  service's own `DATABASE_URL`, and both print which database they
  used: `alembic target: host/database` (staging only) and
  `schema gate target: host/database`. Expect `lr_send_engine_staging`
  on staging and `neondb` on production.
- **An unset `DATABASE_URL` fails the gate** (`not a Postgres URL`)
  instead of passing. The app would otherwise fall back to a local
  SQLite file. On staging, the gate after `alembic upgrade head` is
  what catches a migration that went to that SQLite file instead of
  Neon.
- **Staging auto-deploys from `main`** (On Commit), so a push now
  migrates staging within minutes. Don't push to `main` in the middle
  of a long staging test: the old instance is stopped about 60 seconds
  after the new one goes live (SIGTERM, then SIGKILL 30 seconds later
  by default).
- **Destructive migrations still go across two deploys** (step 5): the
  migration runs while the previous version is still serving.
- First verified 2026-11-30: both builds printed the right target and
  `schema gate: PASS - Schema at repo head (c7e2d9a4f1b3).`

All three were provisioned and configured via each platform's REST API
directly (Render and Vercel personal access tokens, both stored in the
gitignored `.env` — see the "Deployment tooling credentials" comment
there), not by hand through the dashboards. Two real issues came up
during setup, both fixed and worth knowing about if this ever needs
redoing:

- **Neon's pooled connection string doesn't work for this app.** The
  connection string Neon's dashboard shows by default routes through
  their PgBouncer-style pooler, which rejects the `search_path` session
  setting this app's queries rely on (unqualified table names like
  `participants`, not `public.participants`). Fix: use the **direct**
  connection string instead (same credentials, just drop `-pooler` from
  the hostname) — this app manages its own connection pooling anyway, so
  there's no downside to skipping Neon's.
- **Vercel's Deployment Protection was silently blocking public access.**
  Even the production URL returned a redirect to a Vercel SSO login wall
  by default. Disabled via `ssoProtection: null` on the project — if a
  future redeploy or a new Vercel project ever shows the same redirect
  loop instead of the app, this is almost certainly why.

## Free tier limits worth knowing

- **Render free tier**: spins the backend down after ~15 minutes of no
  traffic. The first request after a quiet stretch takes ~30-50 seconds
  to wake back up — expected, not a bug. Fine for testing/internal use;
  would matter for anything time-sensitive at real scale.

  **Open production-readiness item (cutover list):** production
  (`lr-automation-api`) is on this tier, so the first Power Automate
  call after a quiet 15 minutes waits out a 30-50 second cold start.
  That can time out the flow's HTTP action, or trip its retry policy
  into duplicate calls, before the backend even answers. Not solved
  yet; decide before the Send Engine or Graph flows run against
  production (options: a paid instance that doesn't sleep, or a
  scheduled warm-up call ahead of each flow run).
- **Neon free tier**: no forced expiration (unlike Render's free Postgres,
  which auto-deletes after 90 days), but the compute does auto-suspend
  after inactivity and wake on the next query — first query after a
  quiet stretch is slightly slower, same idea as Render's cold start.
- **No persistent disk on Render's free tier** — generated Excel reports
  written to `data/output/` inside the deployed backend do **not**
  survive a redeploy. Not an issue today (reports are still generated
  locally, this deployment is for the dashboard/API), but matters if
  report generation ever needs to happen from the deployed backend
  itself.
- **Batch upload and Regenerate block the whole backend while they
  run.** Both parse/rewrite files inline in the request rather than
  handing off to a background job, and the free tier runs a single
  instance — so for the minutes one of those takes, nothing else is
  served. The frontend gives these two calls a 10-minute timeout
  instead of the usual 60 seconds (`LONG_REQUEST_TIMEOUT_MS` in
  `frontend-next/src/api/client.ts`), because aborting client-side
  does not stop the server: it carries on, and a retry would process
  the same files twice. The real fix is a background job with a
  status endpoint the UI polls — deliberately not built yet, since it
  is a feature rather than a tuning change.

## The Azure question — still open, on purpose

This bridge stack was chosen specifically so that decision didn't have
to be made under pressure. Recap of where that conversation stands:

Nasscom Foundation's stated long-term plan (`ROADMAP.md`) is Power
Automate + Dataverse + Teams/Graph integration — all Microsoft-native.
Hosting the backend on Azure App Service later, once that's real, would
mean one Microsoft tenant and Managed Identity instead of juggling
separate credentials across unrelated clouds, and avoids a second,
harder migration once real participants depend on this. Rough always-on
cost if that happens: ~$13/mo (App Service B1) + ~$15/mo (Azure Database
for PostgreSQL Flexible, Burstable B1ms) ≈ **$28-30/month**, before
checking whether Nasscom Foundation qualifies for Microsoft's nonprofit
Azure credit grant (commonly ~$2,000/year) — that's still an open,
unchecked question for whoever manages the org's Microsoft/Power
Platform licensing.

**Not a decision to make now.** Revisit this once participants/scheduling
are actually close to real, not before.

## How to redeploy or change configuration

**Backend (Render)**, service id `srv-daf7n4ht0dsc73cuhvbg`:
- Env vars (`DATABASE_URL`, `JWT_SECRET_KEY`, `CORS_ALLOWED_ORIGINS`) are
  set via Render's API, not the dashboard, but are visible/editable in
  either place.
- **Env var changes do NOT auto-trigger a new deploy on this platform** —
  confirmed directly. After changing any env var, a deploy has to be
  triggered explicitly (`POST /v1/services/{id}/deploys` on Render's API,
  or "Manual Deploy" in their dashboard) for it to actually take effect.
- Auto-deploy on push to `main` IS enabled, so a normal `git push`
  redeploys the backend automatically.
- **Login rate limit behind Render's proxy** (`lr/api/rate_limit.py`, F6
  in the 2026-09 review): `LOGIN_RATE_LIMIT_TRUSTED_PROXIES` lists the
  proxy addresses (IPs or CIDRs) whose `X-Forwarded-For` is trusted.
  Unset, every login behind Render's proxy shares one bucket (five failed
  logins by anyone lock everyone out for five minutes), and the log says
  so once per process, naming the proxy's address:
  `Login rate limit: request arrived via a proxy at <address> ...`. Set
  it to the range that address belongs to, then trigger a deploy. Don't
  set uvicorn's `FORWARDED_ALLOW_IPS` to `*` - that trusts the header
  from anyone, and lets a client choose its own address.

**Frontend (Vercel)**, project id `prj_AGglWG3J2jlrUMiLv6IPvv2UYE8s`:
- Root Directory is `frontend-next`, framework `vite`,
  `VITE_API_BASE_URL` points at the Render URL above.
- Auto-deploys on push to `main` via the connected GitHub repo.
- If the site ever redirects to `vercel.com/sso-api` instead of loading,
  Deployment Protection got re-enabled somewhere — disable it again via
  `PATCH /v9/projects/{id}` with `"ssoProtection": null`.

**Database (Neon)**:
- Direct (non-pooled) connection string is what's actually in use — see
  the pooler issue above. Don't swap in the dashboard's default pooled
  string without remembering to drop `-pooler` from the hostname again.
- The old local Postgres install (`localhost:5432`, database
  `lr_automation`) still exists on this machine untouched, as a de facto
  backup of everything as of the migration date. Not being actively kept
  in sync — the Neon instance is now the real system of record.

## What doesn't need touching for any of this

- Local development is unaffected — `VITE_API_BASE_URL` unset means
  "same origin," exactly as before, so `npm run build` +
  `uvicorn lr.api.app:app --reload` still works against the local
  database exactly as it always has.
- Migrations and everything else in `ARCHITECTURE.md` stay the same
  regardless of where the pieces are hosted — moving the database's
  *location* doesn't change its schema or how Alembic manages it.
