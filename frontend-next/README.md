# frontend-next

The React rebuild of the Learning Report Automation frontend. See
`REACT_MIGRATION.md` at the repo root for the plan and the domain rules
that must survive the migration.

Until cutover this runs **alongside** the existing frontend:

| Path | App |
| --- | --- |
| `/` | current vanilla frontend (`frontend/`) — unchanged, still the one to use |
| `/next` | this app |

## Requirements

Node 20+ (developed on 24.19.0). Node is a **build-time dependency only** —
nothing new runs in production. Vite compiles to static files that FastAPI
serves exactly as it serves `frontend/` today.

## Install

```
npm ci
```

`node_modules/` and `dist/` are gitignored. The bundle is built at deploy
time, not committed.

## Build

```
npm run build
```

Writes to `frontend-next/dist/`. FastAPI mounts that directory at `/next`
(see `NEXT_FRONTEND_DIR` in `lr/api/app.py`); the mount is skipped entirely
when the directory does not exist, so the backend still starts on a machine
that has never run a build.

## Develop

```
npm run dev
```

Serves on Vite's own port with HMR. Every backend path prefix is proxied
through to `http://127.0.0.1:8000` (see `API_PREFIXES` in `vite.config.ts`) —
without that the browser would treat the API as cross-origin and CORS, which
is pinned to `:8000`, would reject it. **Start uvicorn separately.**

If you add a backend router, add its prefix to `API_PREFIXES` too.

## Stack

Vite · React 19 · TypeScript · Tailwind v4 · shadcn/ui (radix-nova, Lucide icons)

Tailwind v4 is configured in CSS, not a JS config file — the theme tokens
live in `src/index.css` under `@theme` and `:root`/`.dark`.
