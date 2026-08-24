from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from lr.api.dependencies import get_db, PaginationParams
from lr.api.auth import get_current_user, require_role
from lr.api.schemas.common import Page
from lr.api.schemas.reconciliation import (
    ReconciliationMappingOut,
    ReconciliationApproveRequest,
    UnmatchedAttendeeOut,
)
from lr.api.services import reconciliation_service
from lr.api.services.reconciliation_service import (
    DuplicateMappingError,
    ParticipantNotFoundError,
)

router = APIRouter(
    prefix="/reconciliation",
    tags=["reconciliation"],
    dependencies=[Depends(get_current_user)],
)


@router.get("/mappings", response_model=Page[ReconciliationMappingOut])
def list_mappings(
    pagination: PaginationParams = Depends(),
    active: bool | None = Query(None),
    db: Session = Depends(get_db),
):

    items, total = reconciliation_service.list_mappings(
        db, pagination.page, pagination.page_size, active=active
    )

    return Page.build(items, total, pagination.page, pagination.page_size)


@router.get("/pending", response_model=Page[UnmatchedAttendeeOut])
def list_pending(
    pagination: PaginationParams = Depends(),
    classification: str | None = Query(
        None, description="Ignored / Needs Review"
    ),
    reporting_cycle_id: int | None = Query(None),
    technology_id: int | None = Query(None),
    has_suggestion: bool | None = Query(
        None, description="Filter to entries with/without a candidate match"
    ),
    db: Session = Depends(get_db),
):
    """
    The reconciliation review queue - see UnmatchedAttendeeOut.
    """

    items, total = reconciliation_service.list_pending(
        db,
        pagination.page,
        pagination.page_size,
        classification=classification,
        reporting_cycle_id=reporting_cycle_id,
        technology_id=technology_id,
        has_suggestion=has_suggestion,
    )

    return Page.build(items, total, pagination.page, pagination.page_size)


@router.post(
    "/mappings/approve",
    response_model=ReconciliationMappingOut,
    dependencies=[Depends(require_role("admin"))],
)
def approve_mapping(
    request: ReconciliationApproveRequest, db: Session = Depends(get_db)
):

    try:

        return reconciliation_service.approve_mapping(
            db,
            request.zoom_email,
            request.registered_participant_id,
            request.reason,
            request.approved_by,
        )

    except ParticipantNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    except DuplicateMappingError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
