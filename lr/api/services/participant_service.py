"""
Participant queries - data access + the thin business logic
around it (filtering, pagination). Reuses the Participant/
Company ORM models directly; no attendance-resolution logic
lives here (that stays in CompanyReport, see attendance_service.py).
"""

from sqlalchemy import select, func
from sqlalchemy.orm import Session

from lr.db.models import Participant, Company, ParticipantAuditLog
from lr.db import participant_admin


class ParticipantWriteError(Exception):
    """Wraps the (None, error_message) convention
    lr/db/participant_admin.py's write functions use, so the
    API router can turn it into an HTTPException without those
    functions needing to know anything about FastAPI."""


def list_participants(
    db: Session,
    page: int,
    page_size: int,
    company_id: int | None = None,
    is_active: bool | None = None,
    is_spoc: bool | None = None,
    search: str | None = None,
):

    query = select(Participant, Company.name).join(
        Company, Participant.company_id == Company.id
    )

    if company_id is not None:
        query = query.where(Participant.company_id == company_id)

    if is_active is not None:
        query = query.where(Participant.is_active == is_active)

    if is_spoc is not None:
        query = query.where(Participant.is_spoc == is_spoc)

    if search:
        like = f"%{search.strip().lower()}%"
        query = query.where(
            func.lower(Participant.name).like(like)
            | func.lower(Participant.email).like(like)
        )

    total = db.execute(
        select(func.count()).select_from(query.subquery())
    ).scalar_one()

    rows = db.execute(
        query.order_by(Company.name, Participant.name)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    items = [
        {**_participant_dict(participant), "company_name": company_name}
        for participant, company_name in rows
    ]

    return items, total


def get_participant(db: Session, participant_id: int):

    row = db.execute(
        select(Participant, Company.name)
        .join(Company, Participant.company_id == Company.id)
        .where(Participant.id == participant_id)
    ).first()

    if row is None:
        return None

    participant, company_name = row

    return {**_participant_dict(participant), "company_name": company_name}


def get_participant_audit_log(
    db: Session, participant_id: int, page: int, page_size: int
):

    query = select(ParticipantAuditLog).where(
        ParticipantAuditLog.participant_id == participant_id
    )

    total = db.execute(
        select(func.count()).select_from(query.subquery())
    ).scalar_one()

    items = db.execute(
        query.order_by(ParticipantAuditLog.changed_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).scalars().all()

    return items, total


def create_participant(db: Session, **kwargs) -> dict:

    participant, error = participant_admin.create_participant(db, **kwargs)

    if error:
        raise ParticipantWriteError(error)

    return get_participant(db, participant.id)


def update_participant(
    db: Session, participant_id: int, changes: dict, changed_by: str
) -> dict:

    participant, error = participant_admin.update_participant(
        db, participant_id, changes, changed_by
    )

    if error == "not_found":
        return None

    if error:
        raise ParticipantWriteError(error)

    return get_participant(db, participant.id)


def set_active(
    db: Session,
    participant_id: int,
    is_active: bool,
    changed_by: str,
    reason: str | None = None,
) -> dict:

    participant, error = participant_admin.set_active(
        db, participant_id, is_active, changed_by, reason
    )

    if error == "not_found":
        return None

    if error:
        raise ParticipantWriteError(error)

    return get_participant(db, participant.id)


def _participant_dict(participant: Participant) -> dict:

    return {
        "id": participant.id,
        "name": participant.name,
        "email": participant.email,
        "company_id": participant.company_id,
        "is_spoc": participant.is_spoc,
        "is_active": participant.is_active,
        "program_phase": participant.program_phase,
        "created_at": participant.created_at,
        "updated_at": participant.updated_at,
    }
