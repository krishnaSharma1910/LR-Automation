"""
=========================================================
Learning Report Automation

Module:
    lr/deep_mentoring/participants.py

Purpose:
    Loads ACTIVE participants and their companies from Postgres,
    read-only, as the candidate pool for roster_linker.py. Only
    active participants: a roster row must resolve to someone
    the program actually still tracks, same rule as everywhere
    else in this codebase (see feedback_data_correction_policy).
    Reuses the existing lr.db.models ORM classes; the read-only
    guarantee comes from the engine itself (see readonly_db.py),
    not from anything in this module.

Version:
    v2.0.0

Author:
    Krishna Sharma
=========================================================
"""

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from lr.db.models import Company, Participant


def load_active_participants(engine: Engine) -> list:
    """
    Returns one dict per active participant: {"id", "name",
    "email" (normalized), "company_name", "worksheet_name"}.
    """

    with Session(engine) as session:

        rows = session.execute(
            select(Participant, Company)
            .join(Company, Company.id == Participant.company_id)
            .where(Participant.is_active.is_(True))
        ).all()

        return [
            {
                "id": participant.id,
                "name": participant.name,
                "email": participant.email.strip().lower(),
                "company_name": company.name,
                "worksheet_name": company.worksheet_name,
            }
            for participant, company in rows
        ]
