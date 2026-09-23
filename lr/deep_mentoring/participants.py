"""
=========================================================
Learning Report Automation

Module:
    lr/deep_mentoring/participants.py

Purpose:
    Loads participants and companies from Postgres, read-only,
    for linking Deep Mentoring roster rows to their company and
    for populating the output workbook's per-company sheets.
    Reuses the existing lr.db.models ORM classes; the read-only
    guarantee comes from the engine itself (see readonly_db.py),
    not from anything in this module.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from lr.db.models import Company, Participant


def load_participant_lookup(engine: Engine) -> dict:
    """
    Returns {normalized_email: {"name", "email", "company_name",
    "worksheet_name", "is_active"}} for every participant in
    Postgres (active and inactive - Phase 0 found zero inactive
    matches among the roster, but a fresh run shouldn't silently
    assume that stays true).
    """

    with Session(engine) as session:

        rows = session.execute(
            select(Participant, Company)
            .join(Company, Company.id == Participant.company_id)
        ).all()

        return {
            participant.email.strip().lower(): {
                "name": participant.name,
                "email": participant.email.strip().lower(),
                "company_name": company.name,
                "worksheet_name": company.worksheet_name,
                "is_active": participant.is_active,
            }
            for participant, company in rows
        }
