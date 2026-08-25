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
    serves the frontend (frontend/) as static files from this
    same app/origin, so there's no separate server and no CORS
    complexity for local use.

    Run locally with:
        uvicorn lr.api.app:app --reload

Version:
    v1.1.0

Author:
    Krishna Sharma
=========================================================
"""

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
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
)

FRONTEND_DIR = ROOT_DIR / "frontend"

# The React rebuild, served alongside the current frontend rather
# than replacing it, so both can run side by side until the new one
# reaches parity (see REACT_MIGRATION.md). This is a build artefact:
# it only exists after `npm run build` in frontend-next/, and the
# mount is skipped when it doesn't. At cutover this takes over "/"
# and the temporary path goes away.
NEXT_FRONTEND_DIR = ROOT_DIR / "frontend-next" / "dist"
NEXT_FRONTEND_PATH = "/next"


def create_app() -> FastAPI:

    app = FastAPI(
        title="Learning Report Automation API",
        version="1.1.0",
        description=(
            "Backend API sitting between the frontend and the database - "
            "see project docs. Reuses the existing pipeline and reporting "
            "logic rather than reimplementing it."
        ),
    )

    # The frontend is served from this same app/origin (see the
    # StaticFiles mount below), so it doesn't actually need CORS at
    # all - this just covers local development from a raw file or a
    # different port. Update this list (or make it env-driven) to
    # the real deployed origin before this runs anywhere but a
    # developer's machine - a wildcard origin on an authenticated
    # API is a real risk, not a testing convenience worth keeping.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://127.0.0.1:8000",
            "http://localhost:8000",
        ],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(auth.router)
    app.include_router(participants.router)
    app.include_router(companies.router)
    app.include_router(technologies.router)
    app.include_router(attendance.router)
    app.include_router(reporting_cycles.router)
    app.include_router(reconciliation.router)
    app.include_router(batch.router)
    app.include_router(analytics.router)

    @app.get("/health", tags=["health"])
    def health():
        return {"status": "ok"}

    # Must come before the "/" mount below, which is a catch-all -
    # routes are matched in registration order, so anything mounted
    # after it would never be reached.
    if NEXT_FRONTEND_DIR.is_dir():

        # A mount only serves paths *below* it, so the bare "/next"
        # someone actually types into the address bar would 404.
        @app.get(NEXT_FRONTEND_PATH, include_in_schema=False)
        def next_frontend_root():
            return RedirectResponse(f"{NEXT_FRONTEND_PATH}/")

        app.mount(
            NEXT_FRONTEND_PATH,
            StaticFiles(directory=NEXT_FRONTEND_DIR, html=True),
            name="frontend_next",
        )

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
