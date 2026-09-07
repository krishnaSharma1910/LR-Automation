"""
=========================================================
Learning Report Automation

Module:
    users.py

Purpose:
    Super-Admin-only account management - creating an Admin
    account (previously only possible via
    `python -m lr.db.user_admin create` at a terminal),
    deactivating/reactivating one, and permanently deleting one.
    Every route here requires "super_admin" specifically, not
    "admin" - see lr/api/auth.py.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from lr.api.auth import CurrentUser, get_current_user, require_role
from lr.api.dependencies import get_db
from lr.api.schemas.user import UserCreateRequest, UserOut
from lr.api.services import user_service
from lr.api.services.user_service import UserWriteError

router = APIRouter(
    prefix="/users",
    tags=["users"],
    dependencies=[Depends(require_role("super_admin"))],
)


@router.get("", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db)):
    return user_service.list_users(db)


@router.post("", response_model=UserOut, status_code=201)
def create_user(request: UserCreateRequest, db: Session = Depends(get_db)):

    try:
        return user_service.create_user(
            db, request.email, request.password, request.role
        )
    except UserWriteError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{user_id}/deactivate", response_model=UserOut)
def deactivate_user(
    user_id: int,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):

    try:
        updated = user_service.set_active(db, user_id, False, user.id)
    except UserWriteError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    if updated is None:
        raise HTTPException(status_code=404, detail="Account not found")

    return updated


@router.post("/{user_id}/reactivate", response_model=UserOut)
def reactivate_user(
    user_id: int,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):

    try:
        updated = user_service.set_active(db, user_id, True, user.id)
    except UserWriteError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    if updated is None:
        raise HTTPException(status_code=404, detail="Account not found")

    return updated


@router.delete("/{user_id}", status_code=204)
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):

    try:
        deleted = user_service.delete_user(db, user_id, user.id)
    except UserWriteError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    if not deleted:
        raise HTTPException(status_code=404, detail="Account not found")
