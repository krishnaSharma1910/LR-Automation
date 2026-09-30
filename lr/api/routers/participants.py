from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from lr.api.dependencies import get_db, PaginationParams
from lr.api.auth import CurrentUser, require_role
from lr.api.schemas.common import Page
from lr.api.schemas.participant import (
    ParticipantOut,
    ParticipantAuditLogOut,
    ParticipantCreateRequest,
    ParticipantUpdateRequest,
)
from lr.api.schemas.attendance import AttendanceRecordOut
from lr.api.services import participant_service, attendance_service
from lr.api.services.participant_service import ParticipantWriteError

router = APIRouter(
    prefix="/participants",
    tags=["participants"],
    dependencies=[Depends(require_role("admin"))],
)


@router.get("", response_model=Page[ParticipantOut])
def list_participants(
    pagination: PaginationParams = Depends(),
    company_id: int | None = Query(None),
    is_active: bool | None = Query(None),
    is_spoc: bool | None = Query(None),
    search: str | None = Query(None, description="Matches name or email"),
    db: Session = Depends(get_db),
):

    items, total = participant_service.list_participants(
        db,
        pagination.page,
        pagination.page_size,
        company_id=company_id,
        is_active=is_active,
        is_spoc=is_spoc,
        search=search,
    )

    return Page.build(items, total, pagination.page, pagination.page_size)


@router.get("/{participant_id}", response_model=ParticipantOut)
def get_participant(participant_id: int, db: Session = Depends(get_db)):

    participant = participant_service.get_participant(db, participant_id)

    if participant is None:
        raise HTTPException(status_code=404, detail="Participant not found")

    return participant


@router.get(
    "/{participant_id}/audit-log", response_model=Page[ParticipantAuditLogOut]
)
def get_participant_audit_log(
    participant_id: int,
    pagination: PaginationParams = Depends(),
    db: Session = Depends(get_db),
):

    if participant_service.get_participant(db, participant_id) is None:
        raise HTTPException(status_code=404, detail="Participant not found")

    items, total = participant_service.get_participant_audit_log(
        db, participant_id, pagination.page, pagination.page_size
    )

    return Page.build(items, total, pagination.page, pagination.page_size)


@router.get(
    "/{participant_id}/attendance", response_model=Page[AttendanceRecordOut]
)
def get_participant_attendance(
    participant_id: int,
    pagination: PaginationParams = Depends(),
    db: Session = Depends(get_db),
):

    if participant_service.get_participant(db, participant_id) is None:
        raise HTTPException(status_code=404, detail="Participant not found")

    items, total = attendance_service.list_attendance(
        db, pagination.page, pagination.page_size, participant_id=participant_id
    )

    return Page.build(items, total, pagination.page, pagination.page_size)


@router.post(
    "",
    response_model=ParticipantOut,
    status_code=201,
    dependencies=[Depends(require_role("admin"))],
)
def create_participant(
    request: ParticipantCreateRequest,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(require_role("admin")),
):

    try:

        return participant_service.create_participant(
            db,
            name=request.name,
            email=request.email,
            company_id=request.company_id,
            is_spoc=request.is_spoc,
            program_phase=request.program_phase,
            changed_by=user.email,
        )

    except ParticipantWriteError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.patch(
    "/{participant_id}",
    response_model=ParticipantOut,
    dependencies=[Depends(require_role("admin"))],
)
def update_participant(
    participant_id: int,
    request: ParticipantUpdateRequest,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(require_role("admin")),
):

    changes = request.model_dump(exclude_none=True)

    if not changes:
        raise HTTPException(
            status_code=400, detail="No fields provided to update"
        )

    try:

        updated = participant_service.update_participant(
            db, participant_id, changes, user.email
        )

    except ParticipantWriteError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    if updated is None:
        raise HTTPException(status_code=404, detail="Participant not found")

    return updated


@router.post(
    "/{participant_id}/deactivate",
    response_model=ParticipantOut,
    dependencies=[Depends(require_role("admin"))],
)
def deactivate_participant(
    participant_id: int,
    reason: str | None = None,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(require_role("admin")),
):

    updated = participant_service.set_active(
        db, participant_id, is_active=False, changed_by=user.email, reason=reason
    )

    if updated is None:
        raise HTTPException(status_code=404, detail="Participant not found")

    return updated


@router.post(
    "/{participant_id}/reactivate",
    response_model=ParticipantOut,
    dependencies=[Depends(require_role("admin"))],
)
def reactivate_participant(
    participant_id: int,
    reason: str | None = None,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(require_role("admin")),
):

    updated = participant_service.set_active(
        db, participant_id, is_active=True, changed_by=user.email, reason=reason
    )

    if updated is None:
        raise HTTPException(status_code=404, detail="Participant not found")

    return updated
