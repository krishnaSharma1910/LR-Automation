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
)

FRONTEND_DIR = ROOT_DIR / "frontend"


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

    # Permissive for local/testing use - real login (lr/api/auth.py)
    # is what actually gates access to anything sensitive, so an
    # open CORS policy here doesn't weaken that. Worth tightening
    # to a specific origin once this is deployed somewhere real.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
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

    @app.get("/health", tags=["health"])
    def health():
        return {"status": "ok"}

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
