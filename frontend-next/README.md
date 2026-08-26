# frontend-next

The Learning Report Automation frontend. React + TypeScript, served by the
FastAPI backend as static files from the same origin — no separate server,
no CORS complexity for local use.

This replaced an earlier vanilla JS build in a six-phase migration; see
`REACT_MIGRATION.md` at the repo root for how that went and the domain
rules it documents (LMS is not a technology, raw vs capped minutes, SPOC
exclusion, and the rest). The old frontend is gone from the working tree
but still in git history if it's ever needed for reference.

## Requirements

Node 20+ (developed on 24.19.0). Node is a **build-time dependency only** —
nothing new runs in production. Vite compiles to static files that FastAPI
serves.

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

Writes to `frontend-next/dist/`. FastAPI mounts that directory at `/` (see
`FRONTEND_DIR` in `lr/api/app.py`); the mount is skipped entirely when the
directory does not exist, so the backend still starts on a machine that has
never run a build — there is just nothing to serve at `/` until it has.

**Deploying a change requires this step.** Editing a `.tsx` file and
restarting uvicorn is not enough — uvicorn serves whatever is already in
`dist/`, and that only changes when `npm run build` runs again.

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

Vite · React 19 · TypeScript · Tailwind v4 · shadcn/ui (radix-nova, Lucide
icons) · Recharts (code-split into the Analytics page only)

Tailwind v4 is configured in CSS, not a JS config file — the theme tokens
live in `src/index.css` under `@theme` and `:root`/`[data-theme="dark"]`.

## API types

```
npm run types
```

Regenerates `src/api/schema.d.ts` from the backend's live `/openapi.json`
(uvicorn must be running). Import from `src/api/types.ts` rather than the
generated file directly — that file is regenerated wholesale and its
nesting is an implementation detail, not a contract.
