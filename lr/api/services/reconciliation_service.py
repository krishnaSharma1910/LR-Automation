from datetime import datetime, timezone

from sqlalchemy import select, func
from sqlalchemy.orm import Session, aliased

from lr.db.models import (
    ReconciliationMapping,
    Participant,
    UnmatchedAttendee,
    Technology,
    ReportingCycle,
)


def list_mappings(
    db: Session, page: int, page_size: int, active: bool | None = None
):

    query = select(ReconciliationMapping, Participant).join(
        Participant,
        ReconciliationMapping.registered_participant_id == Participant.id,
    )

    if active is not None:
        query = query.where(ReconciliationMapping.active == active)

    total = db.execute(
        select(func.count()).select_from(query.subquery())
    ).scalar_one()

    rows = db.execute(
        query.order_by(ReconciliationMapping.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    items = [_mapping_dict(mapping, participant) for mapping, participant in rows]

    return items, total


class DuplicateMappingError(Exception):
    pass


class ParticipantNotFoundError(Exception):
    pass


def approve_mapping(
    db: Session,
    zoom_email: str,
    registered_participant_id: int,
    reason: str | None,
    approved_by: str,
) -> dict:
    """
    The API-facing equivalent of what
    lr/db/write_path.py's promote_reconciliation_suggestions()
    does automatically for high-confidence matches - this is
    for the human-in-the-loop case: a name-based (low-
    confidence, never auto-applied) lead a person has reviewed
    and confirmed. Same duplicate-detection rule either way:
    one active mapping per zoom_email.
    """

    zoom_email = zoom_email.strip().lower()

    participant = db.get(Participant, registered_participant_id)

    if participant is None:
        raise ParticipantNotFoundError(
            f"No participant with id {registered_participant_id}"
        )

    existing = db.execute(
        select(ReconciliationMapping).where(
            ReconciliationMapping.zoom_email == zoom_email
        )
    ).scalar_one_or_none()

    if existing is not None:
        raise DuplicateMappingError(
            f"{zoom_email} is already mapped to participant "
            f"{existing.registered_participant_id}"
        )

    mapping = ReconciliationMapping(
        zoom_email=zoom_email,
        registered_participant_id=participant.id,
        reason=reason or "Approved via API",
        approved_by=approved_by,
        approved_at=datetime.now(timezone.utc),
        active=True,
    )

    db.add(mapping)
    db.commit()
    db.refresh(mapping)

    return _mapping_dict(mapping, participant)


def list_pending(
    db: Session,
    page: int,
    page_size: int,
    classification: str | None = None,
    reporting_cycle_id: int | None = None,
    technology_id: int | None = None,
    has_suggestion: bool | None = None,
):
    """
    The reconciliation review queue - every attendee this run
    couldn't confidently attribute to a registered participant,
    with NameReconciliation's best candidate (if any) attached.
    See UnmatchedAttendee in lr/db/models.py.
    """

    Suggested = aliased(Participant)

    query = (
        select(UnmatchedAttendee, Technology, ReportingCycle, Suggested)
        .join(Technology, UnmatchedAttendee.technology_id == Technology.id)
        .join(
            ReportingCycle,
            UnmatchedAttendee.reporting_cycle_id == ReportingCycle.id,
        )
        .outerjoin(
            Suggested,
            UnmatchedAttendee.suggested_participant_id == Suggested.id,
        )
    )

    if classification is not None:
        query = query.where(UnmatchedAttendee.classification == classification)

    if reporting_cycle_id is not None:
        query = query.where(
            UnmatchedAttendee.reporting_cycle_id == reporting_cycle_id
        )

    if technology_id is not None:
        query = query.where(UnmatchedAttendee.technology_id == technology_id)

    if has_suggestion is not None:

        condition = UnmatchedAttendee.suggested_participant_id.isnot(None)

        query = query.where(condition if has_suggestion else ~condition)

    total = db.execute(
        select(func.count()).select_from(query.subquery())
    ).scalar_one()

    rows = db.execute(
        query.order_by(UnmatchedAttendee.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    items = [
        {
            "id": record.id,
            "raw_email": record.raw_email,
            "raw_name": record.raw_name,
            "attendance_minutes": record.attendance_minutes,
            "classification": record.classification,
            "reason": record.reason,
            "technology_id": technology.id,
            "technology_name": technology.name,
            "reporting_cycle_id": cycle.id,
            "cohort": cycle.cohort,
            "phase": cycle.phase,
            "month": cycle.month,
            "year": cycle.year,
            "suggested_participant_id": record.suggested_participant_id,
            "suggested_participant_name": (
                suggested.name if suggested else None
            ),
            "suggested_participant_email": (
                suggested.email if suggested else None
            ),
            "suggested_confidence": record.suggested_confidence,
            "updated_at": record.updated_at,
        }
        for record, technology, cycle, suggested in rows
    ]

    return items, total


def _mapping_dict(mapping: ReconciliationMapping, participant: Participant) -> dict:

    return {
        "id": mapping.id,
        "zoom_email": mapping.zoom_email,
        "registered_participant_id": mapping.registered_participant_id,
        "registered_participant_name": participant.name,
        "registered_participant_email": participant.email,
        "reason": mapping.reason,
        "confidence": mapping.confidence,
        "approved_by": mapping.approved_by,
        "approved_at": mapping.approved_at,
        "active": mapping.active,
    }
