# Deployment

How to actually put this online. Written as a living reference for an
ongoing discussion (2026-09) — pick up here after a context reset rather
than re-deriving any of this.

## Current status: nothing is publicly hosted yet

Worth being completely explicit about, since it's easy to assume otherwise
once a Vercel project exists: **the frontend, the backend, and the
database are all currently reachable only from this one computer.**
Nobody else can open a link and see this app right now. Specifically:

- **Backend**: runs at `http://127.0.0.1:8000` — `127.0.0.1` means "this
  exact machine." Not reachable from another device, not reachable from
  the internet, regardless of which `--host` flag it's started with,
  because this machine has no public IP / port-forwarding set up.
- **Frontend**: served *by* that same local backend process
  (`frontend-next/dist/`, via FastAPI's static-file mount) - same
  reachability as the backend, i.e. none, from outside this machine. A
  Vercel project may exist (connected to the GitHub repo), but nothing
  usable has actually deployed there yet - Root Directory and
  `VITE_API_BASE_URL` haven't been set, and there's no backend yet for it
  to call even if they were.
- **Database**: real Postgres, real production data (851 participants,
  the whole roster, every user account) - but **it's a local PostgreSQL
  install on this same computer** (`localhost:5432`), not a cloud
  database. This corrects something I got wrong in an earlier exchange -
  I asked whether it was already cloud-hosted and the answer at the time
  was "yes"; checking `DATABASE_URL` directly just now shows `localhost`.
  It's real, it's been the single source of truth for this entire
  project, but it only exists on this machine and (as far as I know) has
  no backup strategy beyond whatever this computer's own backup/disk
  redundancy provides. If this laptop is lost, wiped, or its disk fails,
  this data goes with it unless something else backs it up.

**Practical consequence**: before anything can be shared with anyone -
even just "look at the frontend" - the database needs to move to a real
cloud-hosted instance first. A cloud-hosted backend (Railway, Azure,
anywhere) cannot reach a database sitting on `localhost` of a machine it
isn't running on.

## The actual order of operations, then

1. **Move Postgres to a real cloud host, and migrate the real data there**
   (new - this wasn't in the plan before the discovery above). Options:
   a managed Postgres from whichever platform ends up hosting the backend
   (Railway Postgres, Azure Database for PostgreSQL, etc.), or a
   dedicated Postgres host (Neon, Supabase) kept separate from the
   compute. Either way: `pg_dump` the current local database, stand up
   the cloud instance, `pg_restore` into it, point `DATABASE_URL` at the
   new instance, confirm `alembic current` matches. Not done yet.
2. **Deploy the backend** somewhere persistent, pointed at that new cloud
   database (see "Backend hosting options" below - not yet decided).
3. **Deploy the frontend to Vercel**, pointed at the deployed backend
   (`VITE_API_BASE_URL`).
4. **Close the CORS loop** - backend's `CORS_ALLOWED_ORIGINS` gets the
   Vercel URL.

Steps 2-4 below were written assuming the database was already handled -
they're still accurate for the backend/frontend/CORS mechanics, but Step 1
(the database move) now has to happen first, and isn't optional.

## Backend hosting options - not yet decided, here's the real tradeoff

This needs a decision before Step 2 above can happen. Laid out plainly:

**Railway or Render** - least setup friction. Connect the repo, it
builds and deploys on push, done in minutes. Cheap at this scale
(~$5-10/mo; Render has a real free tier but cold-starts after 15 min
idle, which is a bad first impression for non-technical staff). No
relationship to anything Microsoft - just a generic cloud host.

**Fly.io** - more control, still cheap, but more hands-on configuration
(its own CLI, Docker-ish setup) - more DevOps knowledge required than
Railway/Render for a solo builder.

**A plain VPS** - most control, most ongoing responsibility (nginx, TLS
certs, OS patching, deploy scripts by hand). Not recommended here -
real ongoing maintenance burden for someone without dedicated ops time.

**Azure App Service** - more setup work up front than Railway (an App
Service Plan, a real deployment pipeline, more dashboard surface to
learn), but the one that matters for *this specific project's* stated
future: `ROADMAP.md`'s plan is Power Automate + Dataverse + Teams/Graph
API integration, all Microsoft-native. Backend living in the same
Microsoft tenant means Managed Identity instead of juggling separate API
keys across two unrelated clouds, and avoids a second, harder migration
later once real participants depend on the app. **Open question, not
yet checked**: Nasscom Foundation is a nonprofit already using Microsoft
tooling heavily (Teams, Power Platform) - Microsoft's nonprofit program
often includes real Azure credit grants, which could make this cheaper
than it looks, or a non-issue either way. Worth confirming with whoever
manages the org's Microsoft/Power Platform licensing before deciding.

**Where this discussion currently stands**: leaning toward Azure App
Service given the explicit "build for the long term, not urgent" framing
- paying the extra setup cost once now beats a forced migration later
under pressure, once hundreds of real participants and a live Dataverse
integration depend on this. Not yet decided or executed. Come back to
this section to continue the conversation.

## Step 2 — Deploy the backend somewhere persistent

Whichever host is chosen, it needs:

- `DATABASE_URL` — pointed at the NEW cloud database from Step 1, not
  the current local one.
- `JWT_SECRET_KEY` — the same secret already in local `.env` (reusing it
  keeps existing sessions/tokens valid; a new one just logs everyone out
  once).
- Start command: `uvicorn lr.api.app:app --host 0.0.0.0 --port $PORT` (a
  `Procfile` with exactly this already exists at the repo root; a
  `runtime.txt` pins the Python version - both written for Railway/Render
  specifically, would need Azure-equivalent config if that's the
  direction chosen instead).
- `CORS_ALLOWED_ORIGINS` — come back and set this in Step 4, once the
  Vercel URL exists.
- A persistent volume/disk mounted at `data/output` (where generated
  Excel reports live) - most of these hosts start a fresh container on
  redeploy, and anything written to local disk in the previous one does
  not carry over otherwise.

### Railway walkthrough (if that's the direction)

1. **New Project → Deploy from GitHub repo**, pick this repository.
2. Railway auto-detects Python from `requirements.txt` and uses the
   existing `Procfile`/`runtime.txt`.
3. **Variables** tab - add `DATABASE_URL`, `JWT_SECRET_KEY` as above.
   Leave `CORS_ALLOWED_ORIGINS` for Step 4.
4. **Settings → Volumes** - add a volume, mount path `/app/data/output`
   (adjust if Railway's build path differs - check the deploy log for
   the actual working directory).
5. Deploy. Railway gives a public URL
   (`https://<something>.up.railway.app`) - open `<that-url>/health` and
   confirm it returns `{"status": "ok"}`. Note this URL for Step 3.

### Azure App Service walkthrough

Not written yet - come back once the hosting decision above is actually
made, and I'll write the equivalent concrete steps (App Service Plan
tier, deployment method, Azure Database for PostgreSQL setup for Step 1,
Blob Storage as the long-term answer to the persistent-disk problem
instead of a mounted volume).

## Step 3 — Deploy the frontend to Vercel

1. Connect this GitHub repo to a new Vercel project (or finish
   configuring the one already connected).
2. **Root Directory**: set to `frontend-next` in the project's settings -
   this is a monorepo-style layout (the frontend is a subdirectory, not
   the repo root), and Vercel needs to be told that explicitly. It
   auto-detects the Vite framework preset from there; no `vercel.json`
   needed.
3. **Environment variable**: `VITE_API_BASE_URL` = the backend URL from
   Step 2, no trailing slash (e.g. `https://lr-automation-api.up.railway.app`).
   This is read at build time (`frontend-next/src/api/client.ts`), so it
   must be set before the first deploy, not added after.
4. Deploy. Note the resulting Vercel URL(s) - the production domain and,
   if you want preview deployments to also work, the per-branch preview
   domain pattern.

## Step 4 — Close the loop: allow the frontend's origin on the backend

Set `CORS_ALLOWED_ORIGINS` on the **backend's** host (from Step 2) to the
Vercel URL(s) from Step 3, comma-separated if there's more than one, e.g.:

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
  backend URL from Step 2, not the Vercel domain itself.
- If login fails with a CORS error specifically (visible in the browser
  console, not a normal error toast), Step 4 hasn't taken effect yet -
  double check the exact origin string matches (including `https://`, no
  trailing slash) and that the backend actually restarted.

## What doesn't need touching for this

- Local development is unaffected - `VITE_API_BASE_URL` unset means "this
  same origin," exactly today's behavior, so `npm run build` +
  `uvicorn lr.api.app:app --reload` keeps working exactly as before,
  against the local database, exactly as it does today.
- Migrations and everything else in `ARCHITECTURE.md` stays the same
  regardless of where the pieces end up hosted - moving the database's
  *location* doesn't change its schema or how Alembic manages it.
