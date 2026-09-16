"""
=========================================================
Learning Report Automation

Module:
    graph_meeting_service.py

Purpose:
    Creates a Teams meeting via Microsoft Graph for a
    scheduled_sessions row, behind
    lr/api/routers/graph_meetings.py.

    Idempotency (item C of the Graph work): a retry must not
    create a second Graph meeting with a different join link
    after some participants already have the first one's. The
    row is loaded with SELECT ... FOR UPDATE and checked for an
    existing graph_event_id before any Graph call is made - not
    graph_online_meeting_id, which can legitimately still be
    null on an already-successful creation (see
    lr/graph/client.py). The row lock closes same-session
    concurrent retries; it does not close a crash between a
    successful Graph call and the commit that records it - that
    residual gap is mitigated (not eliminated) by logging the
    full Graph response before the write, same accepted
    trade-off as the send engine's own begin_nested()/
    IntegrityError tolerance (contract D17).

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import os

from sqlalchemy import select
from sqlalchemy.orm import Session

from lr.core.logger import Logger
from lr.db.models import ScheduledSession
from lr.graph.client import create_teams_meeting

ORGANISER_UPN_ENV = "GRAPH_ORGANISER_UPN"


class SessionNotFoundError(Exception):
    pass


class SessionNotSchedulableError(Exception):
    """subject/webinar_title/starts_at/ends_at is still null - the
    D23 fallback-stub case, or a session posted with delivery_method
    only. There's nothing to put in a Graph event yet; a real
    POST /send-engine/sessions call must land first."""
    pass


class GraphMeetingCreationError(Exception):
    """Wraps a lr.graph failure (GraphNotConfiguredError,
    GraphAuthError, GraphRequestError) with the session id, so the
    router and logs can trace it back to a specific row."""
    pass


def _organiser_upn() -> str:
    upn = os.environ.get(ORGANISER_UPN_ENV, "").strip()
    if not upn:
        raise GraphMeetingCreationError(
            f"{ORGANISER_UPN_ENV} is not set (see .env.example)"
        )
    return upn


def create_meeting_for_session(
    db: Session, session_id: int
) -> tuple[ScheduledSession, bool]:
    """Returns (session, created). created is False both when the
    session already had a meeting AND when nothing has changed about
    that fact by this call - the router treats both as 200, never a
    fresh 201 for a meeting it didn't just create."""

    session_row = db.execute(
        select(ScheduledSession)
        .where(ScheduledSession.id == session_id)
        .with_for_update()
    ).scalar_one_or_none()

    if session_row is None:
        raise SessionNotFoundError(f"No session with id {session_id}")

    if session_row.graph_event_id is not None:
        return session_row, False

    if not (
        session_row.subject
        and session_row.webinar_title
        and session_row.starts_at
        and session_row.ends_at
    ):
        raise SessionNotSchedulableError(
            f"Session {session_id} is missing subject/webinar_title/"
            "starts_at/ends_at - post to /send-engine/sessions first"
        )

    try:
        graph_result = create_teams_meeting(
            organiser_upn=_organiser_upn(),
            subject=session_row.subject,
            start_utc=session_row.starts_at,
            end_utc=session_row.ends_at,
            webinar_title=session_row.webinar_title,
        )
    except GraphMeetingCreationError:
        raise
    except Exception as exc:
        raise GraphMeetingCreationError(
            f"Graph meeting creation failed for session {session_id}: {exc}"
        ) from exc

    # Logged before the write: if the commit below fails, this line
    # is what makes an already-created-but-unrecorded meeting
    # recoverable by hand instead of silently orphaned.
    Logger.info(f"graph: created meeting for session {session_id}: {graph_result}")

    session_row.graph_event_id = graph_result["graph_event_id"]
    session_row.graph_online_meeting_id = graph_result["graph_online_meeting_id"]
    session_row.graph_join_url = graph_result["graph_join_url"]
    session_row.graph_ical_uid = graph_result["graph_ical_uid"]

    db.commit()
    db.refresh(session_row)

    return session_row, True
