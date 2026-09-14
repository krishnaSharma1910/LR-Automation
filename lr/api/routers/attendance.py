from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from lr.api.dependencies import get_db, PaginationParams
from lr.api.auth import require_role
from lr.api.schemas.common import Page
from lr.api.schemas.attendance import AttendanceRecordOut
from lr.api.services import attendance_service

router = APIRouter(
    prefix="/attendance",
    tags=["attendance"],
    dependencies=[Depends(require_role("admin"))],
)


@router.get("", response_model=Page[AttendanceRecordOut])
def list_attendance(
    pagination: PaginationParams = Depends(),
    participant_id: int | None = Query(None),
    company_id: int | None = Query(None),
    technology_id: int | None = Query(None),
    reporting_cycle_id: int | None = Query(None),
    status: str | None = Query(
        None, description="Present / Absent / Ignored / Review"
    ),
    db: Session = Depends(get_db),
):

    items, total = attendance_service.list_attendance(
        db,
        pagination.page,
        pagination.page_size,
        participant_id=participant_id,
        company_id=company_id,
        technology_id=technology_id,
        reporting_cycle_id=reporting_cycle_id,
        status=status,
    )

    return Page.build(items, total, pagination.page, pagination.page_size)
