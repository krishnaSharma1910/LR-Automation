"""
=========================================================
Learning Report Automation

Module:
    graph_meetings.py

Purpose:
    POST /sessions/{session_id}/meeting - creates a Teams
    meeting via Microsoft Graph for an already-posted
    scheduled_sessions row (see
    lr/api/services/graph_meeting_service.py).

    admin-only, not send_engine: send_engine's whole design
    point (contract D9/lr/core/roles.py) is a narrow,
    read-recipients-and-log-deliveries credential. This is a
    Graph-side-effecting write with no stated requirement to
    widen that role's reach.

    Standalone and explicitly triggered - not called from
    inside send_engine_service.create_or_update_session(). That
    function already runs inside db.begin_nested()/
    IntegrityError-retry for a DB race; wrapping a slow external
    HTTP call inside a block designed to retry on a benign
    concurrent-insert would risk firing Graph twice.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from lr.api.auth import require_role
from lr.api.dependencies import get_db
from lr.api.schemas.graph_meeting import MeetingOut
from lr.api.services import graph_meeting_service
from lr.core.roles import ADMIN

router = APIRouter(tags=["graph-meetings"])


@router.post(
    "/sessions/{session_id}/meeting",
    response_model=MeetingOut,
    dependencies=[Depends(require_role(ADMIN))],
)
def create_meeting(session_id: int, response: Response, db: Session = Depends(get_db)):
    """201 for a meeting created by this call, 200 when the session
    already had one - a repeat POST is a correct, idempotent no-op
    (contract-equivalent item C), never a 409."""

    try:
        session_row, created = graph_meeting_service.create_meeting_for_session(
            db, session_id
        )
    except graph_meeting_service.SessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except graph_meeting_service.SessionNotSchedulableError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except graph_meeting_service.GraphMeetingCreationError as exc:
        raise HTTPException(status_code=502, detail=str(exc))

    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK

    return {
        "session_id": session_row.id,
        "graph_event_id": session_row.graph_event_id,
        "graph_online_meeting_id": session_row.graph_online_meeting_id,
        "graph_join_url": session_row.graph_join_url,
        "graph_ical_uid": session_row.graph_ical_uid,
        "created": created,
    }
