"""
=========================================================
Learning Report Automation

Module:
    sandbox_session.py

Purpose:
    Engine/session factory for the roster-snapshot sandbox
    database (see ROSTER_SNAPSHOTS.md, Phase 0). Deliberately
    separate from lr/db/session.py: that module reads
    DATABASE_URL from the environment, which is exactly the
    thing a sandbox must NOT do - if it did, whatever
    DATABASE_URL happens to be set to (production, someone's
    Postgres instance) would decide where sandbox writes land.
    This module hardcodes its own SQLite file instead, so
    every /beta/... route is structurally incapable of ever
    reaching the production database, regardless of
    environment configuration.

    Schema is kept in sync with lr/db/models.py via
    Base.metadata.create_all() (see sandbox_seed.py), not
    Alembic - the sandbox is disposable test data with no
    migration history worth preserving, so "drop and recreate
    from current model definitions" is simpler and always
    correct by construction.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from config.settings import DB_DIR

SANDBOX_DATABASE_URL = f"sqlite:///{(DB_DIR / 'sandbox_roster.db').as_posix()}"

sandbox_engine = create_engine(
    SANDBOX_DATABASE_URL, connect_args={"check_same_thread": False}
)

SandboxSessionLocal = sessionmaker(bind=sandbox_engine, expire_on_commit=False)


def get_sandbox_session() -> Session:
    return SandboxSessionLocal()
