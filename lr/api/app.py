"""
=========================================================
Learning Report Automation

Module:
    app.py

Purpose:
    FastAPI application factory. Mounts every domain router
    behind PostgreSQL/SQLite (whichever DATABASE_URL points at
    - see lr/db/session.py), sitting in front of it rather than
    letting a future frontend touch the database directly.

    Run locally with:
        uvicorn lr.api.app:app --reload

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from fastapi import FastAPI

from lr.api.routers import (
    participants,
    companies,
    technologies,
    attendance,
    reporting_cycles,
    reconciliation,
    batch,
)


def create_app() -> FastAPI:

    app = FastAPI(
        title="Learning Report Automation API",
        version="1.0.0",
        description=(
            "Backend API sitting between the future frontend and the "
            "database - see project docs. Reuses the existing pipeline "
            "and reporting logic rather than reimplementing it."
        ),
    )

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

    return app


app = create_app()
