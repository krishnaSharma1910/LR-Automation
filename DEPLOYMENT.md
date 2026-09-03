# Deployment

How to actually put this online: Vercel for the frontend, a persistent host
for the backend. See [ARCHITECTURE.md](ARCHITECTURE.md) for why it's split
this way rather than all on Vercel.

The steps below need your own accounts/credentials on each platform - I
can't click through a dashboard for you, so this is a checklist, not
something already done.

## Prerequisites (already true today)

- Production PostgreSQL is already cloud-hosted and reachable - no change
  needed here.
- `JWT_SECRET_KEY` is already required from the environment, not
  hardcoded (`lr/api/security.py` refuses to start without it).
- Two-tier accounts exist: Super Admin and Admin (see the "Accounts" page,
  Super-Admin-only). Create the second Admin's login there before or after
  deploying - it works the same locally or in production, same database.

## Step 1 — Deploy the backend somewhere persistent

Vercel's serverless functions don't hold a long-running process or local
disk between requests, and this backend writes real files (generated
Excel reports, the roster snapshot cache) - so it needs a host that keeps
a normal running process: Railway, Render, Fly.io, an Azure App Service, or
a plain VPS all work. Whichever you pick, it needs:

- `DATABASE_URL` — the same production Postgres connection string already
  in use.
- `JWT_SECRET_KEY` — the same secret already in use (reusing it keeps
  existing sessions/tokens valid; a new one just logs everyone out once).
- Start command: `uvicorn lr.api.app:app --host 0.0.0.0 --port $PORT`
  (or whatever port variable the host provides).
- `CORS_ALLOWED_ORIGINS` — **come back and set this in Step 3**, once the
  Vercel URL exists. Leave it unset for now; the backend still works, it
  just won't yet accept browser requests from the Vercel frontend.

Once deployed, note the backend's public URL (e.g.
`https://lr-automation-api.up.railway.app`) - Step 2 needs it.

## Step 2 — Deploy the frontend to Vercel

1. Connect this GitHub repo to a new Vercel project.
2. **Root Directory**: set to `frontend-next` in the project's settings -
   this is a monorepo-style layout (the frontend is a subdirectory, not
   the repo root), and Vercel needs to be told that explicitly. It
   auto-detects the Vite framework preset from there; no `vercel.json`
   needed.
3. **Environment variable**: `VITE_API_BASE_URL` = the backend URL from
   Step 1, no trailing slash (e.g. `https://lr-automation-api.up.railway.app`).
   This is read at build time (`frontend-next/src/api/client.ts`), so it
   must be set before the first deploy, not added after.
4. Deploy. Note the resulting Vercel URL(s) - the production domain and,
   if you want preview deployments to also work, the per-branch preview
   domain pattern.

## Step 3 — Close the loop: allow the frontend's origin on the backend

Set `CORS_ALLOWED_ORIGINS` on the **backend's** host (from Step 1) to the
Vercel URL(s) from Step 2, comma-separated if there's more than one, e.g.:

```
CORS_ALLOWED_ORIGINS=https://your-app.vercel.app,https://your-app-git-main-yourteam.vercel.app
```

Restart/redeploy the backend for the new env var to take effect. Until
this step is done, the deployed frontend will load but every API call will
fail with a CORS error in the browser console - that's expected and
exactly what this step fixes.

## Verifying it worked

- Open the Vercel URL, log in with a real account.
- Open the browser's network tab and confirm requests are going to the
  backend URL from Step 1, not the Vercel domain itself.
- If login fails with a CORS error specifically (visible in the browser
  console, not a normal error toast), Step 3 hasn't taken effect yet -
  double check the exact origin string matches (including `https://`, no
  trailing slash) and that the backend actually restarted.

## What doesn't need touching for this

- Local development is unaffected - `VITE_API_BASE_URL` unset means "this
  same origin," exactly today's behavior, so `npm run build` +
  `uvicorn lr.api.app:app --reload` keeps working exactly as before.
- The database, migrations, and everything else in ARCHITECTURE.md stays
  the same regardless of where the two halves are hosted.
