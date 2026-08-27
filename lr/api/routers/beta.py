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

from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from config.settings import OUTPUT_DIR
from lr.api.auth import get_current_user, require_role
from lr.api.dependencies import PaginationParams, get_sandbox_db
from lr.api.schemas.beta_report import BetaRegenerateResultOut, BetaUploadResultOut
from lr.api.schemas.common import Page
from lr.api.schemas.company import CompanyOut
from lr.api.schemas.participant import (
    ParticipantAuditLogOut,
    ParticipantCreateRequest,
    ParticipantOut,
    ParticipantUpdateRequest,
)
from lr.api.schemas.reporting_cycle import ReportingCycleOut
from lr.api.schemas.technology import TechnologyOut
from lr.api.services import (
    beta_report_service,
    company_service,
    participant_service,
    reporting_cycle_service,
    technology_service,
)
from lr.api.services.beta_report_service import BetaUploadError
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


@router.get("/technologies", response_model=list[TechnologyOut])
def list_technologies(db: Session = Depends(get_sandbox_db)):
    return technology_service.list_technologies(db)


@router.get("/reporting-cycles", response_model=Page[ReportingCycleOut])
def list_reporting_cycles(
    pagination: PaginationParams = Depends(),
    db: Session = Depends(get_sandbox_db),
):

    items, total = reporting_cycle_service.list_reporting_cycles(
        db, pagination.page, pagination.page_size
    )

    return Page.build(items, total, pagination.page, pagination.page_size)


@router.get("/reporting-cycles/{cycle_id}/download")
def download_reporting_cycle(
    cycle_id: int, db: Session = Depends(get_sandbox_db)
):
    """
    Same contract as /reporting-cycles/{id}/download - streams the
    generated file - but resolved under OUTPUT_DIR/beta, where
    every beta-generated workbook lives (see beta_report_service).
    """

    cycle = reporting_cycle_service.get_reporting_cycle_orm(db, cycle_id)

    if cycle is None:
        raise HTTPException(status_code=404, detail="Reporting cycle not found")

    if not cycle.output_filename:
        raise HTTPException(
            status_code=404, detail="No report has been generated for this cycle yet"
        )

    file_path = (OUTPUT_DIR / cycle.output_filename).resolve()

    if OUTPUT_DIR.resolve() not in file_path.parents or not file_path.is_file():
        raise HTTPException(status_code=404, detail="Report file not found on disk")

    return FileResponse(
        path=file_path,
        filename=Path(cycle.output_filename).name,
        media_type=(
            "application/vnd.openxmlformats-officedocument"
            ".spreadsheetml.sheet"
        ),
    )


@router.post(
    "/reporting-cycles/upload",
    response_model=BetaUploadResultOut,
    dependencies=[Depends(require_role("admin"))],
)
async def upload_beta_attendance(
    cohort: str = Form(...),
    phase: str = Form(...),
    month: str = Form(...),
    year: str = Form(...),
    technology_id: int = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_sandbox_db),
):
    """
    The beta page's "Upload" action - see beta_report_service's
    module docstring for why this takes a plain email,minutes CSV
    rather than a real Zoom/LMS export.
    """

    content = await file.read()

    try:

        return beta_report_service.upload_attendance(
            db, cohort, phase, month, year, technology_id, content
        )

    except BetaUploadError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post(
    "/reporting-cycles/{cycle_id}/regenerate",
    response_model=BetaRegenerateResultOut,
    dependencies=[Depends(require_role("admin"))],
)
def regenerate_beta_cycle(cycle_id: int, db: Session = Depends(get_sandbox_db)):

    try:
        return beta_report_service.regenerate(db, cycle_id)
    except (BetaUploadError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/reset", dependencies=[Depends(require_role("admin"))])
def reset_sandbox():
    """
    Wipes and reseeds the sandbox database (see
    lr/db/sandbox_seed.py) - lets a person exploring or testing
    this page start from a known state on demand, e.g. to redo the
    "someone deactivated mid-cycle" click-through from scratch.
    """

    beta_report_service.reset_sandbox()

    return {"status": "reset"}
