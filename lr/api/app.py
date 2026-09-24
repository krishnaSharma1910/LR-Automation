"""
=========================================================
Learning Report Automation

Module:
    app.py

Purpose:
    FastAPI application factory. Mounts every domain router
    behind PostgreSQL/SQLite (whichever DATABASE_URL points at
    - see lr/db/session.py), sitting in front of it rather than
    letting a future frontend touch the database directly. Also
    serves the frontend (frontend-next/dist/) as static files
    from this same app/origin, so there's no separate server and
    no CORS complexity for local use.

    Run locally with:
        uvicorn lr.api.app:app --reload

Version:
    v1.1.0

Author:
    Krishna Sharma
=========================================================
"""

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from config.settings import ROOT_DIR

from lr.api.routers import (
    auth,
    participants,
    companies,
    technologies,
    attendance,
    reporting_cycles,
    reconciliation,
    batch,
    analytics,
    users,
    send_engine,
    graph_meetings,
    graph_attendance,
    deep_mentoring,
)
from lr.api.services import analytics_service
from lr.core.logger import Logger
from lr.db.schema_check import SchemaStatus, check_schema_version
from lr.db.session import DATABASE_URL, engine

# Emergency-only override for the schema-drift gate below - same
# per-request env-var-read pattern as SEND_ENGINE_ENABLED
# (lr/api/routers/send_engine.py), so flipping it takes effect
# without a redeploy.
SKIP_SCHEMA_DRIFT_CHECK_ENV = "SKIP_SCHEMA_DRIFT_CHECK"

# The React app (frontend-next/), built by `npm run build`. This is
# a build artefact - it only exists once that has been run - so the
# mount below is skipped when it hasn't, and the backend still
# starts on a machine that has never built the frontend.
#
# Ran alongside the previous vanilla frontend at a temporary /next
# path through the React migration (see REACT_MIGRATION.md); that
# frontend is gone and this now owns "/" outright.
FRONTEND_DIR = ROOT_DIR / "frontend-next" / "dist"


def _run_schema_check() -> SchemaStatus:
    is_postgres = not DATABASE_URL.startswith("sqlite")
    return check_schema_version(engine, is_postgres=is_postgres)


def _current_schema_status(app: FastAPI):
    """
    Cached once healthy - a schema doesn't drift mid-process, so
    there's nothing to gain re-checking a passing result. But
    re-checked on every request while the cached result is FAILED,
    so running the missing migration heals the service without a
    restart - the entire reason this is a request-blocking
    middleware and not a boot-time crash in the first place (see
    that middleware's own comment). It's one SELECT, and it only
    ever runs while already refusing requests, so the extra query
    is free next to the outage it's ending.
    """

    status = app.state.schema_status

    if status.ok:
        return status

    status = _run_schema_check()
    app.state.schema_status = status

    if status.ok:
        Logger.success(f"Schema check recovered: {status.detail}")

    return status


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Runs the schema-drift check once, at process startup - which
    happens on every deploy anyway, so this is the cheapest possible
    place to catch a database that's missing a migration this code
    already assumes (see lr/db/schema_check.py's module docstring
    for why this exists). See _current_schema_status() for what
    happens to this result afterward - it isn't simply cached
    forever.
    """

    app.state.schema_status = _run_schema_check()

    if app.state.schema_status.ok:
        Logger.success(f"Schema check: {app.state.schema_status.detail}")
    else:
        Logger.error(f"Schema check FAILED: {app.state.schema_status.detail}")

    yield


def create_app() -> FastAPI:

    app = FastAPI(
        title="Learning Report Automation API",
        version="1.1.0",
        description=(
            "Backend API sitting between the frontend and the database - "
            "see project docs. Reuses the existing pipeline and reporting "
            "logic rather than reimplementing it."
        ),
        lifespan=lifespan,
    )

    # Locally, the frontend is served from this same app/origin (see
    # the StaticFiles mount below), so CORS is only needed for local
    # development from a raw file or a different port. Deployed with
    # the frontend on a separate origin (e.g. Vercel) instead, the
    # real deployed origin(s) must be added via CORS_ALLOWED_ORIGINS
    # (comma-separated) in the backend's own environment - read at
    # call time, not import time, so it still picks up .env locally
    # regardless of this module's own import order. A wildcard
    # origin on an authenticated API is a real risk, not a testing
    # convenience worth keeping, so this only ever allows an
    # explicit, known list.
    extra_origins = [
        origin.strip()
        for origin in os.environ.get("CORS_ALLOWED_ORIGINS", "").split(",")
        if origin.strip()
    ]

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://127.0.0.1:8000",
            "http://localhost:8000",
            *extra_origins,
        ],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # JSON compresses extremely well - repeated field names in a
    # list of rows are close to the best case for gzip - so this is
    # a large saving for a small amount of CPU, and it matters most
    # for exactly the payloads that are slowest today: a full page
    # of participants and the analytics aggregate. minimum_size
    # skips the tiny responses where the compression header would
    # cost more than it saves.
    app.add_middleware(GZipMiddleware, minimum_size=500)

    # Refuses every request - /health included - while the database
    # this process is connected to is behind the migration this code
    # was deployed with (see lr/db/schema_check.py). Deliberately not
    # a boot-time crash: a bug in the check itself, or the database
    # briefly relocking during a Neon compute wake, would otherwise
    # crash-loop an already-good deployment. This way the process
    # stays up, logs stay reachable, and the fix is just running the
    # missing migration - no forced redeploy needed, no restart
    # needed either: _current_schema_status() re-checks on every
    # request while failing, so the service starts serving again the
    # moment the migration lands. Placed after CORS/GZip so a drift
    # response still carries CORS headers instead of the frontend
    # seeing an opaque CORS failure on top of the real problem.
    @app.middleware("http")
    async def block_requests_on_schema_drift(request, call_next):

        status = getattr(app.state, "schema_status", None)

        if status is not None and not status.ok:
            status = _current_schema_status(app)

        skip = os.environ.get(
            SKIP_SCHEMA_DRIFT_CHECK_ENV, ""
        ).strip().lower() == "true"

        if status is not None and not status.ok and not skip:

            return JSONResponse(
                status_code=503,
                content={
                    "status": "schema_drift",
                    "detail": status.detail,
                    "repo_head": status.repo_head,
                    "db_version": status.db_version,
                },
            )

        return await call_next(request)

    # The analytics overview is cached (it's the most expensive read
    # in the app and its inputs change rarely), so something has to
    # decide when that cache is wrong. Doing it here, once, rather
    # than at each write path means a new mutating endpoint can
    # never forget to - it just works, and the cost of being
    # over-eager is a single recomputation the next time anyone
    # opens Analytics.
    @app.middleware("http")
    async def clear_derived_caches_after_writes(request, call_next):
        response = await call_next(request)

        if request.method in {"POST", "PUT", "PATCH", "DELETE"} and (
            response.status_code < 400
        ):
            analytics_service.invalidate_overview()

        return response

    app.include_router(auth.router)
    app.include_router(participants.router)
    app.include_router(companies.router)
    app.include_router(technologies.router)
    app.include_router(attendance.router)
    app.include_router(reporting_cycles.router)
    app.include_router(reconciliation.router)
    app.include_router(batch.router)
    app.include_router(analytics.router)
    app.include_router(users.router)
    app.include_router(send_engine.router)
    app.include_router(graph_meetings.router)
    app.include_router(graph_attendance.router)
    app.include_router(deep_mentoring.router)

    @app.get("/health", tags=["health"])
    def health():
        # Only ever reached when the schema-drift middleware above
        # has already let the request through - so "status" here is
        # always "ok". schema_version is what a post-deploy check
        # (DEPLOYMENT.md) reads to confirm two services are actually
        # on the same schema, not just both "up".
        status = getattr(app.state, "schema_status", None)

        return {
            "status": "ok",
            "schema_version": status.db_version if status else None,
        }

    # Registered after every API route above, so a request only
    # falls through to serving frontend files when nothing more
    # specific matched - an API path can never accidentally be
    # shadowed by a static file of the same name.
    if FRONTEND_DIR.is_dir():
        app.mount(
            "/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend"
        )

    return app


app = create_app()
