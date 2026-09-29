# Moving off the shared Neon root credential

> **Status, 2026-09-29: a second exposure, rotation deferred by
> decision.** `neondb_owner`'s password entered this project's own
> session transcript again today, via a Neon branch connection string
> used to validate PR #4 (branch `pr4-validation`, forked from
> production, deleted afterward along with the local file that held the
> string). Same exposure shape as 2026-09-16 below, same underlying
> cause: Neon branches inherit the parent's role passwords at fork time,
> so a "just a validation branch" credential is production's actual live
> password.
>
> **Decision: rotation is deferred, not skipped.** Krishna is currently
> the sole person with access to the portal, Render, Neon, and this
> repo - the exposure sits in a transcript only he can read, so the
> practical risk today doesn't warrant an immediate production password
> reset. This is an accepted risk, not an oversight.
>
> **Trigger: rotate before any other person is given access** to the
> portal, Render, Neon, or the repo - at that point the transcript
> exposure stops being self-contained. When that happens, run the
> rotation in this order (per-branch - a Neon password reset does not
> propagate across branches that already forked from the reset one):
>
> 1. Reset `neondb_owner`'s password on the `send-engine-staging`
>    branch, update `lr-automation-send-engine-staging`'s `DATABASE_URL`
>    on Render, verify (`/health`, forged-login 401).
> 2. Reset `neondb_owner`'s password on the `production` branch, update
>    `lr-automation-api`'s `DATABASE_URL` on Render, verify the same
>    way, plus one real authenticated read and an unchanged
>    `alembic_version`.
> 3. Update the local `DEEP_MENTORING_DATABASE_URL` and
>    `DEEP_MENTORING_WRITE_DATABASE_URL` environment variables (used by
>    `lr/deep_mentoring/cli.py` and `db_import.py`) to the new password -
>    easy to forget, since neither is a Render env var and nothing
>    exercises them by default.
>
> Tracked as a go-live gate - see
> [ROADMAP.md](ROADMAP.md#go-live-gates), alongside the `lr_app`
> least-privilege role below.

> **Status, 2026-09-16: blocked, abandoned. `neondb_owner`'s password
> was reset directly instead.** The `lr_app` role described below was
> created on both branches, and deleted once this was found: the
> ownership transfer in Step 1b (`ALTER TABLE ... OWNER TO lr_app`)
> requires the connected role to hold membership in the role it's
> assigning ownership to, and `neondb_owner` held membership in
> nothing - `pg_auth_members` returned zero rows for it. It could not
> grant itself that membership either, and Neon's console offers no
> way to connect as `neon_superuser`, the role that could have. So the
> transfer was impossible from the console, with no privileged-enough
> role reachable to do it another way.
>
> The "simpler alternative" this doc offered
> (`GRANT neondb_owner TO lr_app`) was reconsidered rather than tried:
> it makes `lr_app` fully equivalent to `neondb_owner` for every
> privilege, not narrower in any way that matters - not meaningfully
> different from staying on `neondb_owner` directly, so it wasn't
> worth the extra role for what it would have bought.
>
> Both Render services are back on `neondb_owner` with the new, reset
> password, verified end to end. This closes the original exposure
> (the old password no longer works), even though the app still runs
> as the database's root role.
>
> Kept below as a record of the plan and why it didn't work, in case
> Neon ever exposes a way to connect as `neon_superuser` or otherwise
> lets a database owner delegate ownership it doesn't itself hold
> membership over. Nothing here is actionable today.

Why: `neondb_owner`'s password has been pasted in plain text in this
project's own chat tool-call history repeatedly, on both the
production and staging branches (Neon branches inherit a parent's
roles at fork time, which is why the same password worked on both).
That is a real exposure of production's root database credential, not
a hygiene nitpick.

**This procedure is run by Krishna, in the Neon and Render consoles.**
The AI stream does not touch Neon or Render for any step below and
never sees the new role's password - only the exact grants it needs,
and an application-side check once it's done. This is deliberate:
rotating a live production credential is exactly the kind of
hard-to-reverse, outward-facing action that gets confirmed and handed
to a human, not run autonomously.

## Why not just reset neondb_owner's password directly

That's step 4, not step 1. Resetting it first, before Render's
`DATABASE_URL` is updated everywhere that uses it, takes production
down the moment the reset happens - the currently-deployed backend
would start failing every request that touches the database. Expand
first (add the new credential everywhere), verify, THEN contract
(retire the old one) - never the other way round.

## Step 1 — create `lr_app`, on BOTH branches

**Run this on the production branch first, then again on the
`send-engine-staging` branch — Neon branches diverge at the fork
point, so a role created on one does not appear on the other.**

In the Neon console's SQL editor, connected as `neondb_owner`, on each
branch:

```sql
-- 1a. The role itself. Set its password however you prefer - Neon's
--     "Create Role" UI can generate and show it to you directly, or
--     run ALTER ROLE lr_app WITH PASSWORD '...' yourself right here.
--     Either way, that value never needs to leave this SQL editor.
CREATE ROLE lr_app WITH LOGIN;

GRANT CONNECT ON DATABASE neondb TO lr_app;   -- "lr_send_engine_staging" on that branch
GRANT USAGE, CREATE ON SCHEMA public TO lr_app;

-- 1b. Ownership transfer, not a privilege grant - this is the part
--     that matters for Alembic. Postgres requires OWNING a table to
--     ALTER it, DROP a constraint on it, or add a column - a GRANT of
--     SELECT/INSERT/UPDATE/DELETE alone is not enough and every
--     migration this project has ever run does exactly these things
--     (add_column, drop_constraint, create_check_constraint, rename
--     column, and so on). Ownership is the one grant shape that keeps
--     every future `alembic upgrade` working exactly as it does today.
DO $$
DECLARE r RECORD;
BEGIN
  FOR r IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP
    EXECUTE format('ALTER TABLE public.%I OWNER TO lr_app', r.tablename);
  END LOOP;
  FOR r IN SELECT sequencename FROM pg_sequences WHERE schemaname = 'public' LOOP
    EXECUTE format('ALTER SEQUENCE public.%I OWNER TO lr_app', r.sequencename);
  END LOOP;
END $$;
```

No `ALTER DEFAULT PRIVILEGES` needed for anything created *after*
this: once `lr_app` is the role Alembic connects as, it is also the
creator of every new table/sequence from here on, and the creator is
the owner by default.

**Verify the transfer actually landed**, same session:

```sql
SELECT tablename, tableowner FROM pg_tables
WHERE schemaname = 'public' AND tableowner <> 'lr_app';
```

Empty result = every table now belongs to `lr_app`. A non-empty
result means the `DO` block didn't reach something (a permissions
issue running it, most likely) - fix that before moving on, not after.

**Simpler alternative, if you'd rather not run the ownership-transfer
block:** `GRANT neondb_owner TO lr_app;` makes `lr_app` a member of
`neondb_owner`, which inherits everything `neondb_owner` can do,
DDL included, with one line. It's a strictly bigger grant than the app
needs (membership in the owning role, not just ownership of the
app's own objects), which is why the ownership-transfer version above
is what's specified as "what the app needs" - but this one-liner is
the pragmatic fallback if the `DO` block hits something version- or
permission-specific in the console.

## Step 2 — staging

Update the `DATABASE_URL` environment variable on the
`lr-automation-send-engine-staging` Render service to `lr_app`'s
connection string (direct, not pooled - see DEPLOYMENT.md) against
the staging database. Render redeploys automatically.

**Verify:**
- `curl https://lr-automation-send-engine-staging.onrender.com/health` → `200`
- `curl -X POST https://lr-automation-send-engine-staging.onrender.com/auth/login -H 'Content-Type: application/json' -d '{"email":"nobody@nasscomfoundation.org","password":"wrong"}'` → `401`, not `500`. A 500 here means the new role can't actually run the login query - stop and fix before touching production.

## Step 3 — production

Same update, on `lr-automation-api`'s `DATABASE_URL`.

**Verify**, in this order:
- `curl https://lr-automation-api.onrender.com/health` → `200`
- The same forged-login curl as step 2, against the production URL → `401`
- One real authenticated read, with an account you already hold
  (your own super_admin login is enough) - confirms a full request,
  not just the login query, works end to end under the new role.
- Alembic version unchanged: `SELECT version_num FROM alembic_version;`
  in the Neon console - this round's changes needed no migration, so
  it should still read `a3c6e9f2b7d5`.

## Step 4 — only after steps 2 and 3 both verify clean

Reset `neondb_owner`'s password (Neon console → Reset password). This
is what actually invalidates the value that's been sitting in this
project's own chat history. Nothing should be using that credential
by this point, so the reset itself should be uneventful - if anything
breaks when you do this, something in steps 2-3 didn't fully switch
over, and that's worth finding now rather than assuming the rotation
is complete.

## Noted for later, not part of this round

Staging and production currently share one root credential because
Neon branches inherit roles at fork time - true of `lr_app` too,
unless it's deliberately split. A compromised staging credential
today can reach production data, since they're the same role/password
pair. Worth splitting into genuinely distinct roles per environment at
some point; not blocking this rotation.

## What the AI stream will check once you say this is done

Only things that need no database password:

- `GET /health` on both services (public).
- The forged-login `POST /auth/login` behavior described above on
  both services, to confirm the app's own connection actually works
  end to end under whichever role Render is using - not just that the
  process started.
- `SELECT version_num FROM alembic_version` and
  `SELECT tablename, tableowner FROM pg_tables WHERE schemaname='public'`
  via the Neon MCP connector, which authenticates through Neon's own
  API token - unrelated to the `neondb_owner`/`lr_app` role password
  either way, so this never involves handling a database credential.

A genuine "log in and read something real" check needs either your
own credentials (which stay with you) or a fresh throwaway account
created the way `service-probe@nasscomfoundation.org` was earlier in
this project - say if you'd like that done once steps 1-3 are
complete.
