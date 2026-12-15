"""
=========================================================
Learning Report Automation

Module:
    sessions.py

Purpose:
    The Sessions page's API: Teams sessions and the monthly report
    each one's attendance goes into, its meeting format and trainers,
    the trainers themselves, and "Add attendance to report"
    (POST /sessions/{id}/attendance/apply - see
    lr/api/services/teams_attendance_service.py). Fetching attendance
    from Graph stays POST /sessions/{id}/attendance/fetch
    (graph_attendance.py).

    admin-only, like the other Graph routes.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from lr.api.auth import require_role
from lr.api.dependencies import PaginationParams, get_db
from lr.api.schemas.common import Page
from lr.api.schemas.sessions import (
    AttendanceApplyOut,
    SessionOut,
    SessionUpdate,
    TrainerCreate,
    TrainerOut,
    TrainerUpdate,
)
from lr.api.services import session_service, teams_attendance_service
from lr.api.services.graph_attendance_service import (
    NoAttendanceDataError,
    SessionNotFoundError,
)
from lr.core.roles import ADMIN

router = APIRouter(tags=["sessions"], dependencies=[Depends(require_role(ADMIN))])


@router.get("/sessions", response_model=Page[SessionOut])
def list_sessions(
    pagination: PaginationParams = Depends(), db: Session = Depends(get_db)
):
    items, total = session_service.list_sessions(db, pagination.page, pagination.page_size)

    return Page.build(items, total, pagination.page, pagination.page_size)


@router.get("/sessions/{session_id}", response_model=SessionOut)
def get_session(session_id: int, db: Session = Depends(get_db)):

    try:
        return session_service.get_session_dict(db, session_id)
    except SessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.patch("/sessions/{session_id}", response_model=SessionOut)
def update_session(
    session_id: int, request: SessionUpdate, db: Session = Depends(get_db)
):
    try:
        return session_service.update_session(
            db, session_id, request.model_dump(exclude_unset=True)
        )
    except SessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except session_service.InvalidSessionChangeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/sessions/{session_id}/attendance/apply", response_model=AttendanceApplyOut)
def apply_attendance(session_id: int, db: Session = Depends(get_db)):
    """
    Adds the session's fetched Teams attendance to its monthly report,
    the way uploading a Zoom file does. Safe to repeat: the session's
    figures are replaced, not added to. A plain `def` (run in the
    threadpool) for the same reason as the upload routes.
    """

    try:
        return teams_attendance_service.apply_attendance(db, session_id)
    except SessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except (NoAttendanceDataError, teams_attendance_service.SessionNotReadyError) as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Adding the attendance failed and nothing was saved: {exc}",
        )


@router.get("/trainers", response_model=list[TrainerOut])
def list_trainers(
    include_inactive: bool = Query(False), db: Session = Depends(get_db)
):
    return session_service.list_trainers(db, include_inactive)


@router.post("/trainers", response_model=TrainerOut, status_code=201)
def create_trainer(request: TrainerCreate, db: Session = Depends(get_db)):

    try:
        return session_service.create_trainer(db, request.model_dump())
    except session_service.InvalidSessionChangeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except session_service.DuplicateTrainerError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.patch("/trainers/{trainer_id}", response_model=TrainerOut)
def update_trainer(
    trainer_id: int, request: TrainerUpdate, db: Session = Depends(get_db)
):
    try:
        return session_service.update_trainer(
            db, trainer_id, request.model_dump(exclude_unset=True)
        )
    except session_service.TrainerNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except session_service.InvalidSessionChangeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except session_service.DuplicateTrainerError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
