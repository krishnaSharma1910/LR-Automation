"""
=========================================================
Learning Report Automation

Module:
    repository.py

Purpose:
    Read-path for the database-backed pipeline. Each
    function here returns data in the EXACT shape the Excel-
    based parser it replaces used to return
    (ParticipantParser.load / ReconciliationParser.load), so
    everything downstream (AttendanceMapper, both
    reconciliation tiers, LearningReport.generate) needs zero
    changes - only where main.py gets the data from changes.

    This is the "read-path swap" milestone: Participant_Master
    / Reconciliation_Master.xlsx stop being read directly by
    the live pipeline. They still exist as the editable surface
    a human uses day to day (until a CRUD frontend replaces
    that), but edits only take effect after being re-imported
    into the database (see lr/db/backfill.py) - editing the
    Excel file alone no longer changes what the next report run
    sees.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import pandas as pd
from sqlalchemy import select

from lr.db.models import Company, Participant, ReconciliationMapping


def load_participants(session):
    """
    Replaces ParticipantParser.load(). Returns only
    is_active participants - a dropped-out participant stops
    being "the current roster" without their historical
    AttendanceRecords being touched.

    Returns (participant_df, stats), matching
    ParticipantParser.load()'s shape exactly: columns
    company/participant_name/email/is_spoc, plus a stats dict
    with the same three keys (duplicates_removed is always 0
    here - the database's unique constraint on email makes a
    duplicate roster row impossible by construction, unlike a
    hand-edited spreadsheet).

    Also includes a "participant_id" column - additive, so it
    doesn't change the shape anything already reading this
    DataFrame by name relies on, but lets the write-path
    (lr/db/write_path.py) resolve which participant an
    attendance row belongs to without a second lookup, since
    that column rides along through the same merge/update
    chain (AttendanceMapper -> AttendanceUpdater) everything
    else already flows through.
    """

    rows = session.execute(
        select(Participant, Company.name)
        .join(Company, Participant.company_id == Company.id)
        .where(Participant.is_active == True)  # noqa: E712
    ).all()

    participant_df = pd.DataFrame(
        [
            {
                "company": company_name,
                "participant_name": participant.name,
                "email": participant.email,
                "is_spoc": participant.is_spoc,
                "participant_id": participant.id,
            }
            for participant, company_name in rows
        ],
        columns=[
            "company", "participant_name", "email", "is_spoc",
            "participant_id"
        ]
    )

    stats = {
        "total_records": len(participant_df),
        "unique_participants": len(participant_df),
        "duplicates_removed": 0,
    }

    return participant_df, stats


def load_reconciliation_mappings(session):
    """
    Replaces ReconciliationParser.load(). Returns only
    active=True mappings. Shape matches exactly: columns
    zoom_email/registered_email, both already normalized
    (stripped/lowercased) at write time - see
    ReconciliationMapping in lr/db/models.py. The DataFrame keeps
    the Reconciliation Master's "zoom_email" column name; only the
    table column was renamed (to source_email).
    """

    rows = session.execute(
        select(ReconciliationMapping, Participant.email)
        .join(
            Participant,
            ReconciliationMapping.registered_participant_id == Participant.id
        )
        .where(ReconciliationMapping.active == True)  # noqa: E712
    ).all()

    return pd.DataFrame(
        [
            {
                "zoom_email": mapping.source_email,
                "registered_email": registered_email,
            }
            for mapping, registered_email in rows
        ],
        columns=["zoom_email", "registered_email"]
    )
