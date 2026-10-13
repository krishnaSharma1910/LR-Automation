from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from lr.api.dependencies import get_db, PaginationParams
from lr.api.auth import require_role
from lr.api.schemas.common import Page
from lr.api.schemas.company import CompanyOut
from lr.api.schemas.attendance import AttendanceRecordOut
from lr.api.services import company_service, attendance_service

router = APIRouter(
    prefix="/companies",
    tags=["companies"],
    dependencies=[Depends(require_role("admin"))],
)


@router.get("", response_model=Page[CompanyOut])
def list_companies(
    pagination: PaginationParams = Depends(),
    active: bool | None = Query(None),
    with_active_participants: bool | None = Query(None),
    db: Session = Depends(get_db),
):

    items, total = company_service.list_companies(
        db, pagination.page, pagination.page_size, active=active,
        with_active_participants=with_active_participants,
    )

    return Page.build(items, total, pagination.page, pagination.page_size)


@router.get("/{company_id}", response_model=CompanyOut)
def get_company(company_id: int, db: Session = Depends(get_db)):

    company = company_service.get_company(db, company_id)

    if company is None:
        raise HTTPException(status_code=404, detail="Company not found")

    return company


@router.get("/{company_id}/attendance", response_model=Page[AttendanceRecordOut])
def get_company_attendance(
    company_id: int,
    pagination: PaginationParams = Depends(),
    technology_id: int | None = Query(None),
    reporting_cycle_id: int | None = Query(None),
    db: Session = Depends(get_db),
):

    if company_service.get_company(db, company_id) is None:
        raise HTTPException(status_code=404, detail="Company not found")

    items, total = attendance_service.list_attendance(
        db,
        pagination.page,
        pagination.page_size,
        company_id=company_id,
        technology_id=technology_id,
        reporting_cycle_id=reporting_cycle_id,
    )

    return Page.build(items, total, pagination.page, pagination.page_size)
