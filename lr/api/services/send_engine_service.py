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
from lr.core.option_sets import EXTERNAL_SYSTEM_DATAVERSE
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


class EmptyRecipientListError(Exception):
    """
    The group resolves and is active, but the recipient list the
    caller would receive is empty (contract D40). Raised instead of
    returning `[]`: an empty array makes the flow's "for each
    participant" loop iterate zero times and report SUCCEEDED with
    nobody contacted and nothing logged as failed - a silent no-op,
    the mirror image of the silent over-send D9 already guards
    against. Checked after the include_spocs filter, not before: a
    group of three SPOCs with include_spocs=false is exactly this
    failure mode too, not just a group with no members at all.
    """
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
    """
    F8: scoped to Dataverse-linked groups only, same as
    group_by_external_ref below - a bare db.get(Group, group_id)
    let a send_engine credential walk every group in the table by
    id, including Deep Mentoring cohorts that have nothing to do
    with the send engine. A group that exists but isn't
    dataverse-linked is refused the same way a nonexistent id is
    (via _usable's GroupNotFoundError -> 404), not with a
    different error - so the response can't be used to tell "no
    such id" apart from "that id is a Deep Mentoring group".
    """

    group = db.execute(
        select(Group).where(
            Group.id == group_id,
            Group.external_system == EXTERNAL_SYSTEM_DATAVERSE,
        )
    ).scalar_one_or_none()

    return _usable(group, f"group with id {group_id}")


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
    # "resolved 712" before anything has been sent - kept even when
    # the count is zero, so the 409 below is still traceable to a
    # specific group and caller in the logs.
    Logger.info(
        f"send-engine: group {group.id} ({group.name!r}, "
        f"ref={group.external_ref}) resolved {len(recipients)} "
        f"recipient(s), include_spocs={include_spocs}, caller={caller}"
    )

    if not recipients:
        raise EmptyRecipientListError(
            f"Group {group.id} ({group.name!r}) has zero recipients with "
            f"include_spocs={include_spocs} - refusing to report success "
            "with nobody to contact"
        )

    return recipients


def _session_by_ref(db: Session, external_ref: str) -> ScheduledSession | None:
    return db.execute(
        select(ScheduledSession).where(
            ScheduledSession.external_system == EXTERNAL_SYSTEM_DATAVERSE,
            ScheduledSession.external_ref == external_ref,
        )
    ).scalar_one_or_none()


def create_or_update_session(db: Session, payload) -> tuple[ScheduledSession, bool]:
    """
    The D23 session endpoint's upsert. Returns (session, created).

    A repeat POST for the same campaign_external_ref (the Campaign
    was edited in Dataverse, or the flow retried) overwrites every
    field here with the latest values - this call is the only source
    of truth for them, unlike a delivery, which only ever touches its
    own recipient row.
    """

    external_ref = payload.campaign_external_ref.lower()

    fields = {
        "subject": payload.subject,
        "webinar_title": payload.webinar_title,
        "delivery_method": payload.delivery_method,
        "starts_at": payload.start_time_utc,
        "ends_at": payload.end_time_utc,
    }

    session_row = _session_by_ref(db, external_ref)
    created = False

    if session_row is None:
        try:
            with db.begin_nested():
                session_row = ScheduledSession(
                    external_system=EXTERNAL_SYSTEM_DATAVERSE,
                    external_ref=external_ref,
                    **fields,
                )
                db.add(session_row)
            created = True
        except IntegrityError:
            # A parallel report for the same Campaign created it first.
            session_row = _session_by_ref(db, external_ref)

    if not created:
        for name, value in fields.items():
            setattr(session_row, name, value)

    db.commit()
    db.refresh(session_row)

    return session_row, created


def _fallback_session_stub(db: Session, external_ref: str) -> ScheduledSession:
    """
    D23's safety net: a delivery for a campaign_external_ref with no
    prior /sessions call. Sets only what a delivery actually knows -
    external_ref - and leaves subject/webinar_title/times/
    delivery_method null. A later /sessions POST for the same ref
    fills the stub in via create_or_update_session() above; nothing
    here invents placeholder values for columns it has no data for.
    """

    session_row = _session_by_ref(db, external_ref)

    if session_row is not None:
        return session_row

    try:
        with db.begin_nested():
            session_row = ScheduledSession(
                external_system=EXTERNAL_SYSTEM_DATAVERSE,
                external_ref=external_ref,
            )
            db.add(session_row)
        return session_row
    except IntegrityError:
        # A parallel delivery (or a /sessions call) for the same
        # campaign created it first.
        return _session_by_ref(db, external_ref)


def _recipient(db: Session, session_id: int, participant_id: int):
    return db.execute(
        select(SessionRecipient).where(
            SessionRecipient.session_id == session_id,
            SessionRecipient.participant_id == participant_id,
        )
    ).scalar_one_or_none()


def _is_eligible_recipient(db: Session, participant: Participant) -> bool:
    """
    F8: the same scope list_recipients() already enforces, applied
    here too - a participant is only a legitimate send_engine
    delivery target if they're active AND a member of at least one
    active Dataverse-linked group. Without this, /deliveries would
    accept any participant_id in the database, including someone
    who has never been reachable through any recipient list this
    credential can read.

    Deliberately "some" group, not "the" group this campaign
    targets: nothing in the schema links a Campaign
    (campaign_external_ref) to the Group it was sent to - group_id
    on ScheduledSession is Deep Mentoring's own field, always NULL
    here. Tightening this further needs a schema change; this is
    the real ceiling without one.
    """

    if not participant.is_active:
        return False

    return db.execute(
        select(GroupMember.participant_id)
        .join(Group, Group.id == GroupMember.group_id)
        .where(
            GroupMember.participant_id == participant.id,
            Group.external_system == EXTERNAL_SYSTEM_DATAVERSE,
            Group.active.is_(True),
        )
        .limit(1)
    ).first() is not None


def record_delivery(db: Session, payload) -> tuple[dict, bool]:
    """
    Returns (result, created). A repeat report for the same session
    and participant updates the one row and counts the attempt.

    A recipient already logged as sent stays sent: a later failed
    attempt can't un-deliver an invitation that arrived.
    """

    participant = db.get(Participant, payload.participant_id)

    # Same exception, same message shape, as "no such participant"
    # below - a participant who exists but isn't an eligible
    # send_engine recipient must be indistinguishable from one who
    # doesn't exist at all. Two different errors here would trade
    # F8's existence-oracle problem for a smaller version of itself.
    if participant is None or not _is_eligible_recipient(db, participant):
        raise ParticipantNotFoundError(
            f"No participant with id {payload.participant_id}"
        )

    session_row = _fallback_session_stub(db, payload.campaign_external_ref.lower())
    db.flush()

    # Already the stored string, validated at the schema boundary
    # (contract D38) - the flow originates this value itself, so
    # there is no Dataverse integer to translate here.
    status = payload.delivery_status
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
                    # Never the flow's attempt-time on a failure: the
                    # flow's own send never happened, so recording a
                    # timestamp for it would say otherwise. See the
                    # matching comment on the update branch below.
                    sent_at=payload.sent_at if status == "sent" else None,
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
            # Same rule as the create branch above: a failed report
            # never sets sent_at. The sent-then-failed case that
            # WOULD otherwise clobber a real sent_at is already
            # excluded by the "if" above - this line only runs for
            # every other transition, where "failed" always means
            # nothing has been delivered yet.
            recipient.sent_at = payload.sent_at if status == "sent" else None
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
