# Deployment

How this is actually hosted, and how to change it later. Written as a
living reference — pick up here after a context reset rather than
re-deriving any of this.

## Current status: live, on a free-tier bridge stack (2026-09-07)

This is deliberately **not** the long-term platform choice — see
"The Azure question" below. It's a $0/month setup meant to carry this
project through the next 2-3 months (before real participants/scheduling
are live), proven out end-to-end rather than left as an unexecuted plan.

- **Frontend**: Vercel — https://lr-automation-krishnasharma1910s-projects.vercel.app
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
4. If a `send-engine-staging`-style branch exists and needs the same
   change, apply it there too, in the same sitting - not "later,
   when something needs it." Two branches silently drifting apart is
   exactly what produced the false "staging schema was wiped" alarm on
   2026-09-16 (see ARCHITECTURE_CONTRACT.md's Graph-direct entries):
   the real cause was one branch simply never having gotten a
   migration the other one had. Parity is cheaper than re-diagnosing
   the gap later.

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
