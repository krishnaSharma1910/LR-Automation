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

import asyncio
import os
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware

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
    sessions,
)
from lr.api.services import analytics_service
from lr.api.upload_limits import UploadSizeLimitMiddleware
from lr.core.logger import Logger
from lr.db.schema_check import SchemaStatus, build_check_engine, check_schema_version
from lr.db.session import DATABASE_URL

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


@lru_cache(maxsize=1)
def _schema_check_engine():
    """Built on first use, not at import - see build_check_engine()
    for why the check has its own engine (connect timeout, no pool)."""

    return build_check_engine(DATABASE_URL)


def _run_schema_check() -> SchemaStatus:
    """Blocking: talks to the database. Only ever called through
    run_in_threadpool() - never directly from async code."""

    is_postgres = not DATABASE_URL.startswith("sqlite")

    if not is_postgres:
        return check_schema_version(None, is_postgres=False)

    return check_schema_version(_schema_check_engine(), is_postgres=True)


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


async def _recheck_schema_status(app: FastAPI) -> SchemaStatus:
    """
    Re-runs the failing check off the event loop. Single-flight:
    while one re-check is running, every other request that arrives
    awaits that same result instead of starting its own - during an
    outage the database sees at most one check at a time, however
    many requests are queued, and none of them blocks the event
    loop meanwhile (the old middleware ran the query directly on
    it, so one slow connect froze every in-flight request).

    No time-based cache on a FAILED result on purpose: healing on
    the very next request after the migration lands is the point
    (see _current_schema_status), and single-flight already bounds
    the load. A healthy result is cached for the life of the
    process, as before.
    """

    loop = asyncio.get_running_loop()
    inflight = getattr(app.state, "schema_check_inflight", None)

    if inflight is None or inflight.done() or inflight.get_loop() is not loop:
        inflight = loop.create_task(run_in_threadpool(_current_schema_status, app))
        app.state.schema_check_inflight = inflight

    # shield: a client disconnecting mid-check cancels its own
    # request, not the check other requests are waiting on.
    return await asyncio.shield(inflight)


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

    app.state.schema_status = await run_in_threadpool(_run_schema_check)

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

    # Refuses every request - /health included - while the database
    # this process is connected to is behind the migration this code
    # was deployed with (see lr/db/schema_check.py), or can't be
    # reached at all. Deliberately not a boot-time crash: a bug in the
    # check itself, or the database briefly relocking during a Neon
    # compute wake, would otherwise crash-loop an already-good
    # deployment. This way the process stays up, logs stay reachable,
    # and the fix is just running the missing migration (or the
    # database coming back) - no forced redeploy needed, no restart
    # needed either: the check re-runs on every request while failing
    # (off the event loop - see _recheck_schema_status()), so the
    # service starts serving again the moment it passes.
    #
    # Registered FIRST, before CORSMiddleware: Starlette wraps each
    # later-added middleware around the earlier ones, so this sits
    # inside CORS and its 503 carries the same CORS headers as any
    # other response - otherwise the browser hides the 503 and the
    # frontend sees an opaque network error on top of the real
    # problem. (It used to be registered after CORS, which made it
    # the outer layer despite a comment saying the opposite.)
    async def block_requests_on_schema_drift(request, call_next):

        status = getattr(app.state, "schema_status", None)

        if status is not None and not status.ok:
            status = await _recheck_schema_status(app)

        skip = os.environ.get(
            SKIP_SCHEMA_DRIFT_CHECK_ENV, ""
        ).strip().lower() == "true"

        if status is not None and not status.ok and not skip:

            return JSONResponse(
                status_code=503,
                content={
                    "status": (
                        "database_unreachable" if status.unreachable
                        else "schema_drift"
                    ),
                    "detail": status.detail,
                    "repo_head": status.repo_head,
                    "db_version": status.db_version,
                },
            )

        return await call_next(request)

    app.add_middleware(BaseHTTPMiddleware, dispatch=block_requests_on_schema_drift)

    # Caps every multipart upload at MAX_UPLOAD_MB before its body
    # is read (see lr/api/upload_limits.py). Added before
    # CORSMiddleware on purpose: Starlette wraps later-added
    # middleware around earlier ones, so this sits INSIDE CORS and
    # its 413 still carries CORS headers - without them the
    # frontend would only see an opaque network error instead of
    # the "upload too large" message.
    app.add_middleware(UploadSizeLimitMiddleware)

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
    app.include_router(sessions.router)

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
