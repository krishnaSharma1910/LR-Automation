"""
=========================================================
Learning Report Automation

Module:
    graph_attendance.py

Purpose:
    Item D, built: POST /sessions/{id}/attendance/fetch pulls every
    currently-available Graph attendance report for a session's
    meeting and stores it; GET /sessions/{id}/attendance/reconciliation
    runs the stored data through the existing reconciliation ladder
    without re-fetching (see lr/api/services/graph_attendance_service.py).

    admin-only, same reasoning as graph_meetings.py: send_engine stays
    a narrow read-recipients/log-deliveries credential.

    The fetch route will 502 until IT grants
    OnlineMeetingArtifact.Read.All and the per-organiser Teams
    application access policy - that is the expected state today, not
    a bug (see the IT follow-up in ARCHITECTURE_CONTRACT.md).

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from lr.api.auth import require_role
from lr.api.dependencies import get_db
from lr.api.schemas.graph_attendance import (
    AttendanceFetchOut,
    AttendanceReconciliationOut,
)
from lr.api.services import graph_attendance_service
from lr.core.roles import ADMIN

router = APIRouter(tags=["graph-attendance"], dependencies=[Depends(require_role(ADMIN))])


@router.post("/sessions/{session_id}/attendance/fetch", response_model=AttendanceFetchOut)
def fetch_attendance(session_id: int, db: Session = Depends(get_db)):

    try:
        stored = graph_attendance_service.fetch_and_store_attendance(db, session_id)
    except graph_attendance_service.SessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except graph_attendance_service.NoOnlineMeetingError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except graph_attendance_service.GraphAttendanceFetchError as exc:
        raise HTTPException(status_code=502, detail=str(exc))

    return {
        "session_id": session_id,
        "reports_fetched": len(stored),
        "report_ids": [row.graph_report_id for row in stored],
    }


@router.get(
    "/sessions/{session_id}/attendance/reconciliation",
    response_model=AttendanceReconciliationOut,
)
def attendance_reconciliation(session_id: int, db: Session = Depends(get_db)):

    try:
        result = graph_attendance_service.reconcile_attendance(db, session_id)
    except graph_attendance_service.SessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except graph_attendance_service.NoAttendanceDataError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    return result
