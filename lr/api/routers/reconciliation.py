from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from lr.api.dependencies import get_db, PaginationParams
from lr.api.auth import CurrentUser, require_role
from lr.api.schemas.common import Page
from lr.api.schemas.reconciliation import (
    ReconciliationMappingOut,
    ReconciliationApproveRequest,
    GuestApproveRequest,
    ReconciliationRejectRequest,
    ReconciliationResetRequest,
    UnmatchedAttendeeOut,
    UnmatchedAttendeeActionOut,
)
from lr.api.services import reconciliation_service
from lr.api.services.reconciliation_service import (
    DuplicateMappingError,
    ParticipantNotFoundError,
    UnmatchedAttendeeNotFoundError,
    InvalidReviewTransitionError,
    NotAGuestError,
)

router = APIRouter(
    prefix="/reconciliation",
    tags=["reconciliation"],
    dependencies=[Depends(require_role("admin"))],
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
    review_status: str | None = Query(
        None, description="pending (default) / approved / rejected"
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
        review_status=review_status,
    )

    return Page.build(items, total, pagination.page, pagination.page_size)


@router.post(
    "/pending/{row_id}/reject",
    response_model=UnmatchedAttendeeActionOut,
    dependencies=[Depends(require_role("admin"))],
)
def reject_unmatched(
    row_id: int,
    request: ReconciliationRejectRequest,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(require_role("admin")),
):
    """
    Confirms this attendee should NOT be linked to any
    registered participant - the "this really doesn't match
    anyone" outcome, as opposed to just leaving it pending
    forever. See reconciliation_service.reject_unmatched.
    """

    try:

        return reconciliation_service.reject_unmatched(
            db, row_id, user.email, request.reason
        )

    except UnmatchedAttendeeNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    except InvalidReviewTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post(
    "/pending/{row_id}/reset",
    response_model=UnmatchedAttendeeActionOut,
    dependencies=[Depends(require_role("admin"))],
)
def reset_unmatched(
    row_id: int,
    request: ReconciliationResetRequest | None = None,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(require_role("admin")),
):
    """
    Undoes an approve or reject, putting a row back to pending -
    the mistake-correction path. See
    reconciliation_service.reset_unmatched for what does and
    doesn't get reverted.
    """

    try:

        return reconciliation_service.reset_unmatched(
            db, row_id, user.email
        )

    except UnmatchedAttendeeNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    except InvalidReviewTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post(
    "/pending/{row_id}/approve-guest",
    response_model=UnmatchedAttendeeActionOut,
    dependencies=[Depends(require_role("admin"))],
)
def approve_guest(
    row_id: int,
    request: GuestApproveRequest,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(require_role("admin")),
):
    """
    Credits a Teams guest who joined with no email to a registered
    participant, for that one session only - no mapping is saved.
    See reconciliation_service.approve_guest.
    """

    try:

        return reconciliation_service.approve_guest(
            db, row_id, request.registered_participant_id, user.email
        )

    except (UnmatchedAttendeeNotFoundError, ParticipantNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    except (InvalidReviewTransitionError, NotAGuestError) as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post(
    "/mappings/approve",
    response_model=ReconciliationMappingOut,
    dependencies=[Depends(require_role("admin"))],
)
def approve_mapping(
    request: ReconciliationApproveRequest,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(require_role("admin")),
):

    try:

        return reconciliation_service.approve_mapping(
            db,
            request.source_email,
            request.registered_participant_id,
            request.reason,
            user.email,
        )

    except ParticipantNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    except DuplicateMappingError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
