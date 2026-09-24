"""
=========================================================
Learning Report Automation

Module:
    lr/deep_mentoring/db_workbook_export.py

Purpose:
    Phase 2's database-backed workbook export - the same workbook
    Phase 1's read-only CLI produces (workbook.py's build_workbook(),
    reused unchanged - this module never touches Excel directly),
    built entirely from the database: groups, group_members,
    deep_mentoring_roster_links, deep_mentoring_attendance,
    deep_mentoring_review_queue, deep_mentoring_warnings,
    participants, companies. No file reads - same rule as
    attendance_import.py; see DEEP_MENTORING.md.

    A linked roster row comes from deep_mentoring_roster_links
    (joined to group_members/participants/companies). An unlinked
    one comes from an open roster_link review row instead - Phase 2
    never persists an "unlinked roster row" anywhere else, since
    db_import.py never creates a group_members row for one (see its
    module docstring).

    One real, known gap versus Phase 1's own workbook: an
    override-resolved link's "note" (the discrepancy an admin
    confirmed, e.g. an email match with an unrelated-looking name)
    isn't persisted by db_import.py, so the Roster Links sheet this
    produces won't highlight that case the way Phase 1's can. Doesn't
    affect the Main sheet or the per-company sheets - those only read
    link_method/the linked participant, never link_note.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from lr.core.option_sets import EXTERNAL_SYSTEM_DEEP_MENTORING
from lr.db.models import (
    Company,
    DeepMentoringAttendance,
    DeepMentoringReviewQueue,
    DeepMentoringRosterLink,
    DeepMentoringWarning,
    Group,
    Participant,
    ScheduledSession,
)
from lr.deep_mentoring.matcher import group_technology_code
from lr.deep_mentoring.workbook import build_workbook


def _linked_roster_rows(db: Session) -> list:

    rows = db.execute(
        select(
            Group.external_ref,
            DeepMentoringRosterLink.roster_email,
            DeepMentoringRosterLink.roster_name,
            DeepMentoringRosterLink.link_method,
            DeepMentoringRosterLink.link_score,
            Participant.email,
            Participant.name,
            Company.name,
            Company.worksheet_name,
        )
        .select_from(DeepMentoringRosterLink)
        .join(Group, Group.id == DeepMentoringRosterLink.group_id)
        .join(Participant, Participant.id == DeepMentoringRosterLink.participant_id)
        .join(Company, Company.id == Participant.company_id)
        .where(Group.external_system == EXTERNAL_SYSTEM_DEEP_MENTORING)
    ).all()

    return [
        {
            "group": external_ref,
            "technology": group_technology_code(external_ref),
            "email": roster_email,
            "name": roster_name,
            "link_method": link_method,
            "link_score": link_score,
            "linked_email": participant_email,
            "linked_name": participant_name,
            "linked_company_name": company_name,
            "linked_worksheet_name": worksheet_name,
            "link_note": None,
        }
        for (
            external_ref, roster_email, roster_name, link_method, link_score,
            participant_email, participant_name, company_name, worksheet_name,
        ) in rows
    ]


def _unlinked_roster_rows(db: Session) -> list:
    """Open roster_link review rows - the only place an unlinked
    roster row's identity survives in Phase 2 (see module
    docstring)."""

    rows = db.execute(
        select(Group.external_ref, DeepMentoringReviewQueue.raw_name,
               DeepMentoringReviewQueue.raw_email)
        .select_from(DeepMentoringReviewQueue)
        .join(Group, Group.id == DeepMentoringReviewQueue.group_id)
        .where(
            DeepMentoringReviewQueue.kind == "roster_link",
            DeepMentoringReviewQueue.resolved_at.is_(None),
        )
    ).all()

    return [
        {
            "group": external_ref,
            "technology": group_technology_code(external_ref),
            "email": raw_email or "",
            "name": raw_name,
            "link_method": "unlinked",
            "link_score": None,
            "linked_email": None,
            "linked_name": None,
            "linked_company_name": None,
            "linked_worksheet_name": None,
            "link_note": None,
        }
        for external_ref, raw_name, raw_email in rows
    ]


def _sessions(db: Session) -> list:
    """Every Deep Mentoring (group external_ref, sequence_number)
    pair a session has been created for - one row per
    scheduled_sessions row with group_id set."""

    return db.execute(
        select(Group.external_ref, ScheduledSession.id, ScheduledSession.sequence_number)
        .select_from(ScheduledSession)
        .join(Group, Group.id == ScheduledSession.group_id)
        .where(Group.external_system == EXTERNAL_SYSTEM_DEEP_MENTORING)
    ).all()


def _attendance(db: Session, session_id_to_group_and_number: dict) -> dict:

    rows = db.execute(
        select(
            DeepMentoringAttendance.scheduled_session_id,
            DeepMentoringAttendance.roster_email,
            DeepMentoringAttendance.minutes,
        )
    ).all()

    attendance: dict = {}

    for session_id, roster_email, minutes in rows:

        group_code, sequence_number = session_id_to_group_and_number[session_id]
        key = (group_code, sequence_number)
        attendance.setdefault(key, {})[roster_email] = minutes

    return attendance


def _review_rows(db: Session, session_id_to_group_and_number: dict) -> list:

    rows = db.execute(
        select(DeepMentoringReviewQueue).where(
            DeepMentoringReviewQueue.resolved_at.is_(None)
        )
    ).scalars().all()

    result = []

    for row in rows:

        if row.kind == "roster_link":

            group_code = db.get(Group, row.group_id).external_ref
            session_number = None

        else:

            group_code, session_number = session_id_to_group_and_number[
                row.scheduled_session_id
            ]

        result.append({
            "kind": row.kind,
            "group": group_code,
            "session": session_number,
            "raw_name": row.raw_name,
            "raw_email": row.raw_email,
            "minutes": row.minutes,
            "candidates": row.candidates or [],
            "reason": row.reason or "",
        })

    return result


def _warning_rows(db: Session) -> list:

    rows = db.execute(
        select(Group.external_ref, DeepMentoringWarning.type, DeepMentoringWarning.detail)
        .select_from(DeepMentoringWarning)
        .join(Group, Group.id == DeepMentoringWarning.group_id)
    ).all()

    return [
        {"type": warning_type, "group": external_ref, "detail": detail}
        for external_ref, warning_type, detail in rows
    ]


def export_workbook(db: Session, output_path) -> dict:
    """
    Builds the same workbook Phase 1's CLI produces, entirely from
    the database - no file reads. Returns a small summary dict
    (roster_rows, sessions, review_rows, warning_rows counts) mainly
    for tests/reporting; the workbook itself is the real output.
    """

    roster_rows = _linked_roster_rows(db) + _unlinked_roster_rows(db)

    sessions = _sessions(db)
    session_id_to_group_and_number = {
        session_id: (external_ref, sequence_number)
        for external_ref, session_id, sequence_number in sessions
    }

    session_numbers = sorted({sequence_number for _, _, sequence_number in sessions})

    processed_sessions_by_group: dict = {}
    for external_ref, _, sequence_number in sessions:
        processed_sessions_by_group.setdefault(external_ref, set()).add(sequence_number)

    attendance = _attendance(db, session_id_to_group_and_number)
    review_rows = _review_rows(db, session_id_to_group_and_number)
    warning_rows = _warning_rows(db)

    build_workbook(
        roster_rows, session_numbers, attendance, processed_sessions_by_group,
        review_rows, warning_rows, output_path,
    )

    return {
        "roster_rows": len(roster_rows),
        "sessions": len(sessions),
        "review_rows": len(review_rows),
        "warning_rows": len(warning_rows),
        "output_path": str(output_path),
    }
