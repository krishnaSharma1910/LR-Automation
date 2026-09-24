"""
=========================================================
Learning Report Automation

Module:
    lr/deep_mentoring/review_resolution.py

Purpose:
    Resolves one Deep Mentoring review row from the portal - either
    kind - replacing hand-editing resolutions.csv/roster_overrides.csv
    for a one-off decision. Same provenance rule as resolved_by
    everywhere else in Deep Mentoring: every resolution names who
    made it (resolved_by), never blank.

    resolve_zoom_attendee() writes the matching deep_mentoring_
    attendance row immediately, so the portal reflects an "assign"
    right away rather than waiting for a re-upload. A later
    re-upload of the same session still finds this resolution (via
    attendance_import._load_resolutions()) and UPDATES that same
    row - never duplicates it, because of the unique constraint on
    (scheduled_session_id, participant_id).

    resolve_roster_link() creates the group membership and roster
    link immediately, the same shape db_import.py's
    roster_overrides.csv path writes (link_method="manual_override").

    Never touches attendance_records/reporting_cycles/
    unmatched_attendees, never creates a participant, never
    reshapes group_members - same constraints as db_import.py and
    attendance_import.py.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from lr.db.models import (
    DeepMentoringAttendance,
    DeepMentoringReviewQueue,
    DeepMentoringRosterLink,
    GroupMember,
    Participant,
    utcnow,
)
from lr.deep_mentoring.roster import normalize_email

VALID_ACTIONS = frozenset({"assign", "reject"})


class ReviewRowNotFoundError(Exception):
    """No review row of this kind exists with this id."""


class AlreadyResolvedError(Exception):
    """This review row was already resolved - resolve once, not
    twice; re-running an upload is what's supposed to keep it
    resolved, not a second manual call."""


class InvalidResolutionError(Exception):
    """The resolution itself doesn't make sense - an unknown
    action, a blank assignee, an assignee who isn't actually
    eligible (not a roster-linked member of this group, or not an
    active participant)."""


def _require_non_blank(value: str, what: str) -> None:

    if not value or not value.strip():
        raise ValueError(f"{what} needs a non-blank resolved_by.")


def _get_open_review_row(db: Session, review_id: int, kind: str) -> DeepMentoringReviewQueue:

    row = db.get(DeepMentoringReviewQueue, review_id)

    if row is None or row.kind != kind:
        raise ReviewRowNotFoundError(f"No {kind} review row with id {review_id}.")

    if row.resolved_at is not None:
        raise AlreadyResolvedError(f"Review row {review_id} was already resolved.")

    return row


def resolve_zoom_attendee(
    db: Session, review_id: int, action: str,
    assigned_email: str | None, resolved_by: str,
) -> DeepMentoringReviewQueue:
    """
    action="assign": assigned_email must already be a
    deep_mentoring_roster_links member of this row's group - the
    same validation matcher.py itself applies to a resolutions.csv
    assignment (an admin can't invent a new member here, only
    attribute the attendance to an existing one).
    action="reject": the attendee is dismissed - never a group
    member, never attendance.
    """

    _require_non_blank(resolved_by, "resolve_zoom_attendee()")

    if action not in VALID_ACTIONS:
        raise InvalidResolutionError(f"Unknown action '{action}' - expected assign or reject.")

    row = _get_open_review_row(db, review_id, "zoom_attendee")

    if action == "reject":

        row.resolution = "reject"

    else:

        if not assigned_email or not assigned_email.strip():
            raise InvalidResolutionError("assign requires assigned_email.")

        normalized = normalize_email(assigned_email)

        roster_link = db.execute(
            select(DeepMentoringRosterLink).where(
                DeepMentoringRosterLink.group_id == row.group_id,
                DeepMentoringRosterLink.roster_email == normalized,
            )
        ).scalar_one_or_none()

        if roster_link is None:
            raise InvalidResolutionError(
                f"'{assigned_email}' is not a roster-linked member of this group."
            )

        source = f"Review resolution: '{row.raw_name}' ({row.raw_email or 'no email'})"

        existing = db.execute(
            select(DeepMentoringAttendance).where(
                DeepMentoringAttendance.scheduled_session_id == row.scheduled_session_id,
                DeepMentoringAttendance.participant_id == roster_link.participant_id,
            )
        ).scalar_one_or_none()

        if existing is None:
            db.add(DeepMentoringAttendance(
                scheduled_session_id=row.scheduled_session_id,
                participant_id=roster_link.participant_id,
                roster_email=roster_link.roster_email,
                roster_name=roster_link.roster_name,
                link_method=roster_link.link_method,
                link_score=roster_link.link_score,
                source=source,
                minutes=row.minutes or 0,
                captured_at=utcnow(),
            ))
        else:
            existing.minutes = row.minutes or 0
            existing.source = source
            existing.captured_at = utcnow()

        row.resolution = normalized

    row.resolved_at = utcnow()
    row.resolved_by = resolved_by

    db.commit()

    return row


def resolve_roster_link(
    db: Session, review_id: int, action: str,
    participant_email: str | None, resolved_by: str,
) -> DeepMentoringReviewQueue:
    """
    action="assign": participant_email must be an ACTIVE
    participant - creates the group membership and roster link
    immediately (link_method="manual_override"), same shape
    db_import.py's roster_overrides.csv path writes.
    action="reject": this roster row is permanently dismissed -
    never a group member, never a roster link. (Unlike
    roster_overrides.csv, which has no reject concept - the portal
    adds one so a genuinely invalid roster row doesn't sit open
    forever.)
    """

    _require_non_blank(resolved_by, "resolve_roster_link()")

    if action not in VALID_ACTIONS:
        raise InvalidResolutionError(f"Unknown action '{action}' - expected assign or reject.")

    row = _get_open_review_row(db, review_id, "roster_link")

    if action == "reject":

        row.resolution = "reject"

    else:

        if not participant_email or not participant_email.strip():
            raise InvalidResolutionError("assign requires participant_email.")

        normalized = normalize_email(participant_email)

        participant = db.execute(
            select(Participant).where(
                Participant.email == normalized, Participant.is_active.is_(True),
            )
        ).scalar_one_or_none()

        if participant is None:
            raise InvalidResolutionError(
                f"'{participant_email}' is not an active participant."
            )

        existing_member = db.execute(
            select(GroupMember).where(
                GroupMember.group_id == row.group_id,
                GroupMember.participant_id == participant.id,
            )
        ).scalar_one_or_none()

        if existing_member is None:
            db.add(GroupMember(
                group_id=row.group_id, participant_id=participant.id,
                added_by=resolved_by,
            ))
            # The roster-link row below references this pair via a
            # composite FK - it must exist for real before that
            # insert, not just be pending in this Session.
            db.flush()

        roster_email = row.raw_email or normalized

        existing_link = db.execute(
            select(DeepMentoringRosterLink).where(
                DeepMentoringRosterLink.group_id == row.group_id,
                DeepMentoringRosterLink.participant_id == participant.id,
            )
        ).scalar_one_or_none()

        if existing_link is None:
            db.add(DeepMentoringRosterLink(
                group_id=row.group_id, participant_id=participant.id,
                roster_email=roster_email, roster_name=row.raw_name,
                link_method="manual_override", link_score=100.0,
                imported_by=resolved_by,
            ))
        else:
            existing_link.roster_email = roster_email
            existing_link.roster_name = row.raw_name
            existing_link.link_method = "manual_override"
            existing_link.link_score = 100.0
            existing_link.imported_by = resolved_by

        row.resolution = (
            f"Linked via manual_override to '{participant.name}' ({participant.email})."
        )

    row.resolved_at = utcnow()
    row.resolved_by = resolved_by

    db.commit()

    return row
