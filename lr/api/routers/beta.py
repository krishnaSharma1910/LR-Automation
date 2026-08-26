"""
=========================================================
Learning Report Automation

Module:
    beta.py

Purpose:
    Roster-snapshot feature routes (see ROSTER_SNAPSHOTS.md).
    Everything under /beta is bound to get_sandbox_db, never
    get_db - there is no code path from this router into the
    production database. Reuses the exact same service-layer
    functions the production /participants and /companies
    routers call (participant_service, company_service - both
    already take a plain Session and know nothing about which
    engine it's bound to), so business logic can't drift between
    the two surfaces; only the session differs.

    Auth is unchanged - the same login/JWT as the rest of the
    app, since a user's identity isn't sandboxed, only the
    roster data they're operating on. Real users, throwaway
    data.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from lr.api.auth import get_current_user, require_role
from lr.api.dependencies import PaginationParams, get_sandbox_db
from lr.api.schemas.common import Page
from lr.api.schemas.company import CompanyOut
from lr.api.schemas.participant import (
    ParticipantAuditLogOut,
    ParticipantCreateRequest,
    ParticipantOut,
    ParticipantUpdateRequest,
)
from lr.api.services import company_service, participant_service
from lr.api.services.participant_service import ParticipantWriteError

router = APIRouter(
    prefix="/beta",
    tags=["beta"],
    dependencies=[Depends(get_current_user)],
)


@router.get("/participants", response_model=Page[ParticipantOut])
def list_participants(
    pagination: PaginationParams = Depends(),
    company_id: int | None = Query(None),
    is_active: bool | None = Query(None),
    is_spoc: bool | None = Query(None),
    search: str | None = Query(None, description="Matches name or email"),
    db: Session = Depends(get_sandbox_db),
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


@router.get("/participants/{participant_id}", response_model=ParticipantOut)
def get_participant(participant_id: int, db: Session = Depends(get_sandbox_db)):

    participant = participant_service.get_participant(db, participant_id)

    if participant is None:
        raise HTTPException(status_code=404, detail="Participant not found")

    return participant


@router.get(
    "/participants/{participant_id}/audit-log",
    response_model=Page[ParticipantAuditLogOut],
)
def get_participant_audit_log(
    participant_id: int,
    pagination: PaginationParams = Depends(),
    db: Session = Depends(get_sandbox_db),
):

    if participant_service.get_participant(db, participant_id) is None:
        raise HTTPException(status_code=404, detail="Participant not found")

    items, total = participant_service.get_participant_audit_log(
        db, participant_id, pagination.page, pagination.page_size
    )

    return Page.build(items, total, pagination.page, pagination.page_size)


@router.post(
    "/participants",
    response_model=ParticipantOut,
    status_code=201,
    dependencies=[Depends(require_role("admin"))],
)
def create_participant(
    request: ParticipantCreateRequest, db: Session = Depends(get_sandbox_db)
):

    try:

        return participant_service.create_participant(
            db,
            name=request.name,
            email=request.email,
            company_id=request.company_id,
            is_spoc=request.is_spoc,
            program_phase=request.program_phase,
            changed_by=request.changed_by,
        )

    except ParticipantWriteError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.patch(
    "/participants/{participant_id}",
    response_model=ParticipantOut,
    dependencies=[Depends(require_role("admin"))],
)
def update_participant(
    participant_id: int,
    request: ParticipantUpdateRequest,
    db: Session = Depends(get_sandbox_db),
):

    changes = request.model_dump(exclude={"changed_by"}, exclude_none=True)

    if not changes:
        raise HTTPException(
            status_code=400, detail="No fields provided to update"
        )

    try:

        updated = participant_service.update_participant(
            db, participant_id, changes, request.changed_by
        )

    except ParticipantWriteError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    if updated is None:
        raise HTTPException(status_code=404, detail="Participant not found")

    return updated


@router.post(
    "/participants/{participant_id}/deactivate",
    response_model=ParticipantOut,
    dependencies=[Depends(require_role("admin"))],
)
def deactivate_participant(
    participant_id: int,
    changed_by: str = "api",
    reason: str | None = None,
    db: Session = Depends(get_sandbox_db),
):

    updated = participant_service.set_active(
        db, participant_id, is_active=False, changed_by=changed_by, reason=reason
    )

    if updated is None:
        raise HTTPException(status_code=404, detail="Participant not found")

    return updated


@router.post(
    "/participants/{participant_id}/reactivate",
    response_model=ParticipantOut,
    dependencies=[Depends(require_role("admin"))],
)
def reactivate_participant(
    participant_id: int,
    changed_by: str = "api",
    reason: str | None = None,
    db: Session = Depends(get_sandbox_db),
):

    updated = participant_service.set_active(
        db, participant_id, is_active=True, changed_by=changed_by, reason=reason
    )

    if updated is None:
        raise HTTPException(status_code=404, detail="Participant not found")

    return updated


@router.get("/companies", response_model=Page[CompanyOut])
def list_companies(
    pagination: PaginationParams = Depends(),
    active: bool | None = Query(None),
    db: Session = Depends(get_sandbox_db),
):

    items, total = company_service.list_companies(
        db, pagination.page, pagination.page_size, active=active
    )

    return Page.build(items, total, pagination.page, pagination.page_size)
