"""
=========================================================
Learning Report Automation

Module:
    lr/deep_mentoring/attendance_import.py

Purpose:
    Deep Mentoring Phase 2 step (b)'s write path: matches one Zoom
    export against one (group, session) using matcher.py exactly as
    Phase 1 does, then writes the result - deep_mentoring_attendance
    rows for matched, linked roster members, and
    deep_mentoring_review_queue rows (kind="zoom_attendee") for
    attendees nobody could confidently match.

    Reads roster identity from the DATABASE only -
    deep_mentoring_roster_links (roster_email/roster_name/
    link_method/link_score) joined to group_members/participants -
    never the roster workbook or roster_overrides.csv. Those files
    live under data/deep_mentoring/ on Krishna's machine; a deployed
    server has neither, and roster-linking belongs in
    db_import.py's deliberate, out-of-band import, not recomputed
    inside a web request (see DEEP_MENTORING.md). This module makes
    zero calls into roster.py/roster_linker.py.

    A roster row with no linked participant simply isn't in
    deep_mentoring_roster_links yet, so it can't appear in
    group_roster_rows and can't be matched here at all - it stays
    invisible to attendance capture until db_import.py resolves it.
    That's a narrower case than Phase 1's read-only workbook (which
    could still show an unlinked row as "Present, not matched"),
    but every roster row is linked as of step (a)'s re-run, so it
    doesn't affect today's numbers; see DEEP_MENTORING.md.

    Idempotent per (scheduled_session, participant): re-uploading
    the same or a corrected file for the same session UPDATES the
    existing attendance row (new minutes/source/captured_at)
    rather than duplicating or erroring. A session itself is
    upserted by (group_id, sequence_number) - the admin picks a
    group and a session number; nothing requires a separate
    session-creation step first.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from lr.core.option_sets import EXTERNAL_SYSTEM_DEEP_MENTORING
from lr.db.models import (
    DeepMentoringAttendance,
    DeepMentoringReviewQueue,
    DeepMentoringRosterLink,
    DeepMentoringWarning,
    Group,
    Participant,
    ScheduledSession,
    utcnow,
)
from lr.deep_mentoring.matcher import match_zoom_file


class GroupNotFoundError(Exception):
    """No active Deep Mentoring group (external_system=
    "deep_mentoring") with this id."""


def _get_or_create_session(db: Session, group_id: int, sequence_number: int) -> tuple:
    """Upserts by (group_id, sequence_number) - the same pair the
    migration's partial unique index enforces. Returns
    (session, created)."""

    existing = db.execute(
        select(ScheduledSession).where(
            ScheduledSession.group_id == group_id,
            ScheduledSession.sequence_number == sequence_number,
        )
    ).scalar_one_or_none()

    if existing is not None:
        return existing, False

    try:
        with db.begin_nested():
            session_row = ScheduledSession(
                group_id=group_id, sequence_number=sequence_number,
            )
            db.add(session_row)
            db.flush()
    except IntegrityError:
        session_row = db.execute(
            select(ScheduledSession).where(
                ScheduledSession.group_id == group_id,
                ScheduledSession.sequence_number == sequence_number,
            )
        ).scalar_one()
        return session_row, False

    return session_row, True


def _load_all_deep_mentoring_roster_rows(db: Session) -> list:
    """
    Every Deep Mentoring group's linked members, shaped exactly as
    matcher.py expects a roster row: "email"/"name" are the
    ROSTER-side identity (deep_mentoring_roster_links.roster_email/
    roster_name - what the person typed on the roster form, which
    is sometimes a different address/spelling than their Postgres
    identity), "linked_email"/"linked_name" are the participant's
    own identity, "group" is the group's external_ref (e.g.
    "DM-AI-15 (B2)"), and "linked_participant_id" is what
    import_attendance() writes deep_mentoring_attendance rows
    against.

    One query, all Deep Mentoring groups - not just the group being
    matched, because matcher.py's group-inference-disagreement
    warning needs to see every group's members to notice an
    attendee who belongs somewhere else entirely.
    """

    rows = db.execute(
        select(
            Group.external_ref,
            DeepMentoringRosterLink.participant_id,
            DeepMentoringRosterLink.roster_email,
            DeepMentoringRosterLink.roster_name,
            DeepMentoringRosterLink.link_method,
            DeepMentoringRosterLink.link_score,
            Participant.email,
            Participant.name,
        )
        .select_from(DeepMentoringRosterLink)
        .join(Group, Group.id == DeepMentoringRosterLink.group_id)
        .join(Participant, Participant.id == DeepMentoringRosterLink.participant_id)
        .where(Group.external_system == EXTERNAL_SYSTEM_DEEP_MENTORING)
    ).all()

    return [
        {
            "group": external_ref,
            "email": roster_email,
            "name": roster_name,
            "link_method": link_method,
            "link_score": link_score,
            "linked_participant_id": participant_id,
            "linked_email": participant_email,
            "linked_name": participant_name,
        }
        for (
            external_ref, participant_id, roster_email, roster_name,
            link_method, link_score, participant_email, participant_name,
        ) in rows
    ]


def _load_group_and_roster(db: Session, group_id: int) -> tuple:
    """Returns (group, group_code, all_roster_rows, group_roster_rows) -
    all_roster_rows carries every Deep Mentoring group (matcher.py's
    full_roster, used only for the group-inference warning);
    group_roster_rows is this group's members alone."""

    group = db.get(Group, group_id)

    if group is None or group.external_system != EXTERNAL_SYSTEM_DEEP_MENTORING:
        raise GroupNotFoundError(f"No Deep Mentoring group with id {group_id}.")

    group_code = group.external_ref

    all_roster_rows = _load_all_deep_mentoring_roster_rows(db)

    group_roster_rows = [
        row for row in all_roster_rows if row["group"] == group_code
    ]

    return group, group_code, all_roster_rows, group_roster_rows


def _load_resolutions(db: Session, session_id: int, group_code: str, sequence_number: int) -> dict:
    """
    {(group, session, raw_name, raw_email): "reject" | assign_email}
    built from this session's already-RESOLVED zoom_attendee review
    rows (see review_resolution.py) - the database equivalent of
    Phase 1's resolutions.csv. Always applied automatically: a
    resolution a portal admin already made must never be re-asked
    on a later re-upload, and matcher.py's own resolution-application
    (present_minutes gets the assigned email, or the row is dropped
    for "reject") is exactly what makes a re-upload update the
    existing deep_mentoring_attendance row instead of duplicating it
    - the unique constraint on (scheduled_session_id, participant_id)
    does the rest.
    """

    rows = db.execute(
        select(DeepMentoringReviewQueue).where(
            DeepMentoringReviewQueue.scheduled_session_id == session_id,
            DeepMentoringReviewQueue.kind == "zoom_attendee",
            DeepMentoringReviewQueue.resolved_at.is_not(None),
        )
    ).scalars().all()

    return {
        (group_code, sequence_number, row.raw_name, row.raw_email or ""): row.resolution
        for row in rows
    }


def import_attendance(
    db: Session,
    group_id: int,
    sequence_number: int,
    zoom_df,
    source_filename: str,
    imported_by: str,
) -> dict:
    """
    zoom_df: a DeepMentoringZoomParser.load()'d DataFrame.

    imported_by: who/what ran this import - stored on every
    deep_mentoring_review_queue row this call creates, same
    provenance requirement as db_import.py's imported_by.

    Commits once at the end (all-or-nothing for one file) and
    returns a summary dict. No file reads and no roster-linking
    computation happen here - see this module's docstring. Already-
    resolved review rows for this session are loaded from the
    database and applied automatically (see _load_resolutions()) -
    there's no resolutions.csv parameter any more.
    """

    if not imported_by or not imported_by.strip():
        raise ValueError("import_attendance() needs a non-blank imported_by.")

    group, group_code, all_roster_rows, group_roster_rows = _load_group_and_roster(
        db, group_id,
    )

    session_row, session_created = _get_or_create_session(
        db, group_id, sequence_number
    )

    resolutions = _load_resolutions(db, session_row.id, group_code, sequence_number)

    outcome = match_zoom_file(
        zoom_df, group_code, sequence_number, group_roster_rows, all_roster_rows,
        resolutions, source_filename,
    )

    roster_by_email = {row["email"]: row for row in group_roster_rows}

    attendance_created = 0
    attendance_updated = 0
    warnings = [warning["detail"] for warning in outcome.warnings]

    for roster_email, minutes in outcome.present_minutes.items():

        roster_row = roster_by_email[roster_email]
        participant_id = roster_row["linked_participant_id"]

        # Defensive only: every row in group_roster_rows came from
        # deep_mentoring_roster_links, which never has a NULL
        # participant_id by construction (see db_import.py) - this
        # can't actually happen, but a warning beats a KeyError if
        # that ever stops being true.
        if participant_id is None:
            warnings.append(
                f"'{roster_row['name']}' ({roster_email}) attended but has "
                "no linked participant on record - resolve their roster "
                "link before attendance can be recorded for them."
            )
            continue

        existing = db.execute(
            select(DeepMentoringAttendance).where(
                DeepMentoringAttendance.scheduled_session_id == session_row.id,
                DeepMentoringAttendance.participant_id == participant_id,
            )
        ).scalar_one_or_none()

        if existing is None:

            db.add(DeepMentoringAttendance(
                scheduled_session_id=session_row.id,
                participant_id=participant_id,
                roster_email=roster_row["email"],
                roster_name=roster_row["name"],
                link_method=roster_row["link_method"],
                link_score=roster_row["link_score"],
                source=source_filename,
                minutes=minutes,
                captured_at=utcnow(),
            ))
            attendance_created += 1

        else:

            existing.roster_email = roster_row["email"]
            existing.roster_name = roster_row["name"]
            existing.link_method = roster_row["link_method"]
            existing.link_score = roster_row["link_score"]
            existing.source = source_filename
            existing.minutes = minutes
            existing.captured_at = utcnow()
            attendance_updated += 1

    review_created = 0
    review_existing = 0

    for review_row in outcome.review_rows:

        raw_email = review_row["raw_email"] or None

        already_open = db.execute(
            select(DeepMentoringReviewQueue.id).where(
                DeepMentoringReviewQueue.scheduled_session_id == session_row.id,
                DeepMentoringReviewQueue.kind == "zoom_attendee",
                DeepMentoringReviewQueue.raw_name == review_row["raw_name"],
                DeepMentoringReviewQueue.raw_email == raw_email,
                DeepMentoringReviewQueue.resolved_at.is_(None),
            )
        ).first()

        if already_open is not None:
            review_existing += 1
            continue

        db.add(DeepMentoringReviewQueue(
            group_id=group_id,
            scheduled_session_id=session_row.id,
            kind="zoom_attendee",
            raw_name=review_row["raw_name"],
            raw_email=raw_email,
            reason=review_row.get("resolution_error") or "No confident match.",
            candidates=review_row["candidates"],
            minutes=review_row["minutes"],
        ))
        review_created += 1

    # Warnings are informational only, never "resolved" - replaced
    # wholesale for this session on every upload rather than
    # deduped/accumulated, same as Phase 1's workbook always
    # regenerating from scratch (see DeepMentoringWarning's
    # docstring).
    db.query(DeepMentoringWarning).filter(
        DeepMentoringWarning.scheduled_session_id == session_row.id
    ).delete(synchronize_session=False)

    for warning in outcome.warnings:
        db.add(DeepMentoringWarning(
            group_id=group_id,
            scheduled_session_id=session_row.id,
            type=warning["type"],
            detail=warning["detail"],
        ))

    db.commit()

    return {
        "session_id": session_row.id,
        "session_created": session_created,
        "present": len(outcome.present_minutes),
        "attendance_created": attendance_created,
        "attendance_updated": attendance_updated,
        "review_created": review_created,
        "review_existing": review_existing,
        "warnings": warnings,
    }
