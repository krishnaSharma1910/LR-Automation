"""
=========================================================
Learning Report Automation

Module:
    sandbox_seed.py

Purpose:
    Resets and repopulates the roster-snapshot sandbox database
    (see ROSTER_SNAPSHOTS.md, Phase 0) with a realistic slice of
    real-shaped data - enough to click through the feature being
    built without touching production data at all.

    Companies and technologies are seeded via the exact same
    config-driven sync_companies()/sync_technologies() the real
    pipeline uses (lr/db/roster_sync.py), so the sandbox's shape
    matches production (all 25 real companies, all real
    technologies with their real minute caps) rather than an
    invented approximation. Participants are hand-written -
    there's no sandbox equivalent of Participant_Master.xlsx to
    sync from, and a small explicit list is easier to reason
    about while building than a large synthetic one.

    Schema is built by running the REAL Alembic migration chain
    against the sandbox file (not Base.metadata.create_all()) -
    the whole point of a sandbox for this feature is to prove a
    new migration actually applies cleanly before it's ever run
    against production, which create_all() would silently skip
    past (it builds straight from current model definitions,
    never touching migration files at all).

    Safe to re-run at any time: deletes the sandbox file and
    rebuilds it from scratch, so it always starts from a clean,
    known state at the current migration head.

Usage:
    python -m lr.db.sandbox_seed

Version:
    v2.0.0

Author:
    Krishna Sharma
=========================================================
"""

import os
import subprocess

from config.settings import ROOT_DIR
from lr.core.logger import Logger
from lr.db.models import Company, Participant
from lr.db.roster_sync import sync_companies, sync_technologies
from lr.db.sandbox_session import (
    SANDBOX_DATABASE_URL,
    SandboxSessionLocal,
    sandbox_engine,
)


def _rebuild_schema_via_alembic() -> None:
    """
    Runs `alembic upgrade head` in a fresh subprocess with
    DATABASE_URL overridden to the sandbox file - a real OS
    environment variable always wins over .env (see
    lr/db/session.py), and a fresh process guarantees
    lr.db.session.DATABASE_URL is computed from THIS override,
    never a value some other already-imported module cached
    from the real .env.
    """

    env = {**os.environ, "DATABASE_URL": SANDBOX_DATABASE_URL}

    subprocess.run(
        ["python", "-m", "alembic", "upgrade", "head"],
        cwd=ROOT_DIR,
        env=env,
        check=True,
    )

# (name, email, company_name, is_spoc, is_active, program_phase)
SEED_PARTICIPANTS = [
    ("Asha Menon", "asha.menon@aon-seed.example", "Aon", False, True, "Phase 2"),
    ("Rohit Verma", "rohit.verma@aon-seed.example", "Aon", False, True, "Phase 2"),
    ("Priya Nair", "priya.nair@aon-seed.example", "Aon", False, True, "Phase 1+2"),
    ("Vidhita Khanna", "vidhita.khanna@aon-seed.example", "Aon", True, True, None),
    ("Karan Malhotra", "karan.malhotra@aon-seed.example", "Aon", False, False, "Phase 2"),
    ("Neha Kulkarni", "neha.kulkarni@bosch-seed.example", "Bosch", False, True, "Phase 2"),
    ("Sameer Joshi", "sameer.joshi@bosch-seed.example", "Bosch", False, True, "Phase 2"),
    ("Divya Shetty", "divya.shetty@bosch-seed.example", "Bosch", True, True, None),
    (
        "Arjun Rao",
        "arjun.rao@cognizant-seed.example",
        "Cognizant Technology Solutions",
        False,
        True,
        "Phase 2",
    ),
    (
        "Meera Iyer",
        "meera.iyer@cognizant-seed.example",
        "Cognizant Technology Solutions",
        False,
        True,
        "Phase 2",
    ),
    (
        "Vikram Desai",
        "vikram.desai@cognizant-seed.example",
        "Cognizant Technology Solutions",
        False,
        False,
        "Phase 1",
    ),
]


def seed_sandbox() -> None:

    Logger.info(f"Resetting sandbox database at {sandbox_engine.url}")

    sandbox_engine.dispose()
    sandbox_path = sandbox_engine.url.database
    if sandbox_path and os.path.exists(sandbox_path):
        os.remove(sandbox_path)

    _rebuild_schema_via_alembic()

    session = SandboxSessionLocal()

    try:

        companies = sync_companies(session)
        sync_technologies(session)

        for name, email, company_name, is_spoc, is_active, program_phase in (
            SEED_PARTICIPANTS
        ):

            session.add(
                Participant(
                    name=name,
                    email=email,
                    company_id=companies[company_name].id,
                    is_spoc=is_spoc,
                    is_active=is_active,
                    program_phase=program_phase,
                )
            )

        session.commit()

        company_count = session.query(Company).count()
        participant_count = session.query(Participant).count()

        Logger.success(
            f"Sandbox seeded: {company_count} companies, "
            f"{participant_count} participants "
            f"({len(SEED_PARTICIPANTS)} hand-seeded)"
        )

    finally:
        session.close()


if __name__ == "__main__":
    seed_sandbox()
