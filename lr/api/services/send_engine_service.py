"""
=========================================================
Learning Report Automation

Module:
    send_engine_service.py

Purpose:
    Group resolution and the delivery log behind
    lr/api/routers/send_engine.py.

    Recipients come from group_members joined to live
    participants - never from reporting_cycle_participants.
    Cycle snapshots exclude SPOCs by design
    (lr/db/roster_snapshot.py), so reading recipients from them
    would silently drop every SPOC and make include_spocs=true
    do nothing.

    The delivery log is safe to call concurrently for the same
    Campaign: the send engine may report recipients in parallel,
    so both "create the session" and "create the recipient row"
    tolerate losing a race to an identical request.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from lr.core.logger import Logger
from lr.core.option_sets import (
    DELIVERY_STATUS_FROM_DATAVERSE,
    EXTERNAL_SYSTEM_DATAVERSE,
)
from lr.db.models import (
    Group,
    GroupMember,
    Participant,
    ScheduledSession,
    SessionRecipient,
    utcnow,
)

ERROR_DETAIL_MAX_LENGTH = 2000


class GroupNotFoundError(Exception):
    pass


class ParticipantNotFoundError(Exception):
    pass


def _usable(group: Group | None, label: str) -> Group:
    """An inactive group is refused, not answered with an empty
    list: an empty recipient list lets the flow "succeed" while
    inviting nobody, and nobody notices."""

    if group is None:
        raise GroupNotFoundError(f"No {label}")

    if not group.active:
        raise GroupNotFoundError(f"{label[0].upper()}{label[1:]} is inactive")

    return group


def group_by_id(db: Session, group_id: int) -> Group:
    return _usable(db.get(Group, group_id), f"group with id {group_id}")


def group_by_external_ref(db: Session, external_ref: str) -> Group:

    external_ref = external_ref.lower()

    group = db.execute(
        select(Group).where(
            Group.external_system == EXTERNAL_SYSTEM_DATAVERSE,
            Group.external_ref == external_ref,
        )
    ).scalar_one_or_none()

    return _usable(group, f"group with Dataverse ref {external_ref}")


def list_recipients(
    db: Session, group: Group, include_spocs: bool, caller: str
) -> list[dict]:

    query = (
        select(Participant.id, Participant.name, Participant.email, Participant.is_spoc)
        .join(GroupMember, GroupMember.participant_id == Participant.id)
        .where(
            GroupMember.group_id == group.id,
            Participant.is_active.is_(True),
        )
        .order_by(Participant.id)
    )

    if not include_spocs:
        query = query.where(Participant.is_spoc.is_(False))

    recipients = [row._asdict() for row in db.execute(query)]

    # The line a production dry-run is read from: it is what shows
    # "resolved 712" before anything has been sent.
    Logger.info(
        f"send-engine: group {group.id} ({group.name!r}, "
        f"ref={group.external_ref}) resolved {len(recipients)} "
        f"recipient(s), include_spocs={include_spocs}, caller={caller}"
    )

    return recipients


def _session_by_ref(db: Session, external_ref: str) -> ScheduledSession | None:
    return db.execute(
        select(ScheduledSession).where(
            ScheduledSession.external_system == EXTERNAL_SYSTEM_DATAVERSE,
            ScheduledSession.external_ref == external_ref,
        )
    ).scalar_one_or_none()


def _upsert_session(db: Session, payload) -> ScheduledSession:

    external_ref = payload.campaign_external_ref.lower()

    fields = {
        "subject": payload.subject,
        "webinar_title": payload.webinar_title,
        "session_type": payload.session_type,
        "delivery_method": payload.delivery_method,
        "starts_at": payload.start_time_utc,
        "ends_at": payload.end_time_utc,
    }

    session_row = _session_by_ref(db, external_ref)

    if session_row is None:
        try:
            with db.begin_nested():
                session_row = ScheduledSession(
                    external_system=EXTERNAL_SYSTEM_DATAVERSE,
                    external_ref=external_ref,
                    **fields,
                )
                db.add(session_row)
            return session_row
        except IntegrityError:
            # A parallel report for the same Campaign created it first.
            session_row = _session_by_ref(db, external_ref)

    # The Campaign may have been edited in Dataverse since the first
    # report; the latest report is the truth about it.
    for name, value in fields.items():
        setattr(session_row, name, value)

    return session_row


def _recipient(db: Session, session_id: int, participant_id: int):
    return db.execute(
        select(SessionRecipient).where(
            SessionRecipient.session_id == session_id,
            SessionRecipient.participant_id == participant_id,
        )
    ).scalar_one_or_none()


def record_delivery(db: Session, payload) -> tuple[dict, bool]:
    """
    Returns (result, created). A repeat report for the same session
    and participant updates the one row and counts the attempt.

    A recipient already logged as sent stays sent: a later failed
    attempt can't un-deliver an invitation that arrived.
    """

    participant = db.get(Participant, payload.participant_id)

    if participant is None:
        raise ParticipantNotFoundError(
            f"No participant with id {payload.participant_id}"
        )

    session_row = _upsert_session(db, payload)
    db.flush()

    status = DELIVERY_STATUS_FROM_DATAVERSE[payload.delivery_status]
    error_detail = (
        payload.error_detail[:ERROR_DETAIL_MAX_LENGTH]
        if payload.error_detail is not None
        else None
    )
    now = utcnow()

    recipient = _recipient(db, session_row.id, participant.id)
    created = False

    if recipient is None:
        try:
            with db.begin_nested():
                recipient = SessionRecipient(
                    session_id=session_row.id,
                    participant_id=participant.id,
                    recipient_name=payload.recipient_name,
                    recipient_email=participant.email,
                    delivery_status=status,
                    error_detail=error_detail,
                    sent_at=payload.sent_at,
                    attempt_count=1,
                    last_attempt_at=now,
                )
                db.add(recipient)
            created = True
        except IntegrityError:
            recipient = _recipient(db, session_row.id, participant.id)

    if not created:
        # Incremented in SQL, so two simultaneous repeats both count.
        recipient.attempt_count = SessionRecipient.attempt_count + 1
        recipient.last_attempt_at = now

        if not (recipient.delivery_status == "sent" and status == "failed"):
            recipient.delivery_status = status
            recipient.sent_at = payload.sent_at
            recipient.error_detail = error_detail
            recipient.recipient_name = payload.recipient_name
            recipient.recipient_email = participant.email

    db.commit()
    db.refresh(recipient)

    return {
        "session_id": session_row.id,
        "recipient_id": recipient.id,
        "delivery_status": recipient.delivery_status,
        "attempt_count": recipient.attempt_count,
    }, created
