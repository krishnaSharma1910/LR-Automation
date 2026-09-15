"""
=========================================================
Learning Report Automation

Module:
    send_engine.py

Purpose:
    The Campaign Send Engine's endpoints for the transition
    (Architecture Contract clause 4a, D16, D17): read a group's
    recipients, and log each delivery. Only the send_engine role
    reaches them - not service, not admin, not super_admin.

    Test-data safety (contract D9) is enforced here rather than
    left to the flow's configuration:

    - Every read names a group, by id or by Dataverse GUID. No
      route returns participants without one, and
      tests/test_send_engine.py fails if one is ever added.
    - The routes answer 404 unless SEND_ENGINE_ENABLED is "true"
      in this deployment's own environment. The staging backend
      sets it. Production does not until cutover is explicitly
      approved, so a flow pointed at the production URL by mistake
      reaches nothing.
    - Every read logs how many recipients it resolved, which is
      what a production dry-run is read from.
    - A group that resolves to zero recipients (no members, or every
      member filtered out by include_spocs) is a 409, not an empty
      200 (contract D40) - the mirror image of D9: a silent no-op is
      as dangerous as a silent over-send.

    See SEND_ENGINE_STAGING.md for the staging path these guard.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import os

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response, status
from sqlalchemy.orm import Session

from lr.api.auth import CurrentUser, require_role
from lr.api.dependencies import get_db
from lr.api.schemas.send_engine import (
    GUID_PATTERN,
    DeliveryLogOut,
    DeliveryLogRequest,
    RecipientOut,
    SessionCreateOut,
    SessionCreateRequest,
)
from lr.api.services import send_engine_service
from lr.core.roles import SEND_ENGINE

ENABLED_ENV = "SEND_ENGINE_ENABLED"


def require_send_engine_enabled() -> None:
    """Read per request, not at import, so the switch is exactly
    what this process's environment says right now. Runs before
    authentication: a disabled deployment is indistinguishable from
    one without these routes."""

    if os.environ.get(ENABLED_ENV, "").strip().lower() != "true":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")


# One instance, so FastAPI resolves it once per request even though
# both the router and the routes that need the caller depend on it.
send_engine_account = require_role(SEND_ENGINE)

router = APIRouter(
    prefix="/send-engine",
    tags=["send-engine"],
    dependencies=[
        Depends(require_send_engine_enabled),
        Depends(send_engine_account),
    ],
)

INCLUDE_SPOCS = Query(
    ...,
    description=(
        "Required, with no default. Whether a SPOC is invited is the "
        "campaign's decision, so the caller must state it."
    ),
)


def _recipients(db: Session, group, include_spocs: bool, user: CurrentUser):
    """Shared by both recipient routes, so the D40 empty-list guard
    (contract D40) applies to both without duplicating the try/except."""

    try:
        return send_engine_service.list_recipients(db, group, include_spocs, user.email)
    except send_engine_service.EmptyRecipientListError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.get("/groups/{group_id}/participants", response_model=list[RecipientOut])
def group_participants(
    group_id: int,
    include_spocs: bool = INCLUDE_SPOCS,
    user: CurrentUser = Depends(send_engine_account),
    db: Session = Depends(get_db),
):

    try:
        group = send_engine_service.group_by_id(db, group_id)
    except send_engine_service.GroupNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    return _recipients(db, group, include_spocs, user)


@router.get(
    "/groups/by-external-ref/{external_ref}/participants",
    response_model=list[RecipientOut],
)
def group_participants_by_external_ref(
    external_ref: str = Path(..., pattern=GUID_PATTERN),
    include_spocs: bool = INCLUDE_SPOCS,
    user: CurrentUser = Depends(send_engine_account),
    db: Session = Depends(get_db),
):
    """
    For the transition only: "Get Groups for Campaign" stays on
    Dataverse, so the flow holds a Dataverse Group GUID, not a
    Postgres id. A separate path keeps the two kinds of id from
    ever being confused. A GUID with no matching group is a 404,
    so an unpopulated groups table fails the run loudly instead of
    inviting nobody.
    """

    try:
        group = send_engine_service.group_by_external_ref(db, external_ref)
    except send_engine_service.GroupNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    return _recipients(db, group, include_spocs, user)


@router.post("/sessions", response_model=SessionCreateOut)
def create_session(
    payload: SessionCreateRequest,
    response: Response,
    db: Session = Depends(get_db),
):
    """
    Posted once per Campaign, before its recipients (contract D23) -
    not once per recipient. Failing here means nothing has been sent
    yet, which is the point of the split: a bad subject or a
    malformed time is caught before any participant has mail in
    their inbox, not after.

    201 for a new session, 200 for a repeat post (the Campaign was
    edited in Dataverse, or the flow retried) that updated an
    existing one - both are correct outcomes, never a 409.
    """

    session_row, created = send_engine_service.create_or_update_session(db, payload)

    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK

    return {
        "session_id": session_row.id,
        "external_ref": session_row.external_ref,
        "lifecycle_status": session_row.lifecycle_status,
    }


@router.post("/deliveries", response_model=DeliveryLogOut)
def log_delivery(
    payload: DeliveryLogRequest,
    response: Response,
    db: Session = Depends(get_db),
):
    """201 for a new recipient row, 200 for a repeat report of one
    already logged - never 409, which would fail the flow run for
    behaviour that is correct."""

    try:
        result, created = send_engine_service.record_delivery(db, payload)
    except send_engine_service.ParticipantNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK

    return result
