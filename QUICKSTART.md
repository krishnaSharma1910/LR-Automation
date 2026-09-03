# Quickstart

See [ARCHITECTURE.md](ARCHITECTURE.md) for how the system fits together and
what's been built, [ROADMAP.md](ROADMAP.md) for what's planned next, or
[DEPLOYMENT.md](DEPLOYMENT.md) to put it online (Vercel + a backend host).

## Start the server

```
python -m uvicorn lr.api.app:app --host 127.0.0.1 --port 8000 --reload
```

Open **http://127.0.0.1:8000** (app) or **http://127.0.0.1:8000/docs** (API). Requires
`.env` (`DATABASE_URL`, etc.) to already exist at repo root — it does, don't recreate it.

## Stop the server

`Ctrl+C` in the terminal it's running in. If it was started in the background instead,
kill it directly (Windows): `taskkill /F /IM python.exe` (also kills any other running
Python process — fine on a dev machine, but check `tasklist` first if that matters).

## Frontend changes need a rebuild

The server serves the **built** frontend (`frontend-next/dist/`), not live source.

```
cd frontend-next
npm run build
```

Refresh the browser (hard refresh if styles/JS look stale) — no server restart needed.

## Run the tests

**Stop the server first.** On Windows, it holds a lock on the sandbox SQLite file, and
any test that reseeds the sandbox will fail with `PermissionError` while it's running.

```
python -m pytest -q
```

Restart the server after.

## If `node`/`npm` aren't found

Node is installed but not always on `PATH` in this shell. Prefix commands with:

```
export PATH="/c/Program Files/nodejs:$PATH"
```

## After changing a backend API schema

Regenerate the frontend's TypeScript types (server must be running):

```
cd frontend-next
npm run types
```

## Branches

- `main` — deployable, currently up to date with everything merged.
- `feature/roster-snapshots` — merged into `main` already; kept around, not deleted yet.
