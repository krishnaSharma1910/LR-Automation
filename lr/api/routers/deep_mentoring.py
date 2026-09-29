"""
=========================================================
Learning Report Automation

Module:
    lr/api/routers/deep_mentoring.py

Purpose:
    Deep Mentoring Phase 2's admin-only endpoints: upload a Zoom
    export and write real attendance
    (lr/deep_mentoring/attendance_import.py), list groups and open
    review rows, resolve a review row from the portal
    (lr/deep_mentoring/review_resolution.py), and download the
    database-backed workbook
    (lr/deep_mentoring/db_workbook_export.py). No file reads at
    request time anywhere in this router - see each module's own
    docstring.

    Never creates a group - groups come from db_import.py's roster
    import, run separately (see DEEP_MENTORING.md); the upload
    endpoint 404s on an unknown or non-Deep-Mentoring group_id.

Version:
    v1.1.0

Author:
    Krishna Sharma
=========================================================
"""

import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Path as PathParam, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from lr.api.auth import CurrentUser, require_role
from lr.api.dependencies import get_db
from lr.api.schemas.deep_mentoring import (
    DeepMentoringAttendanceImportOut,
    DeepMentoringGroupOut,
    ResolveRosterLinkRequest,
    ResolveZoomAttendeeRequest,
    ReviewResolutionOut,
    ReviewSessionSummaryOut,
    RosterLinkReviewOut,
    ZoomAttendeeReviewOut,
)
from lr.core.option_sets import EXTERNAL_SYSTEM_DEEP_MENTORING
from lr.core.roles import ADMIN
from lr.db.models import DeepMentoringReviewQueue, Group, ScheduledSession
from lr.deep_mentoring.attendance_import import GroupNotFoundError, import_attendance
from lr.deep_mentoring.db_workbook_export import export_workbook
from lr.deep_mentoring.review_resolution import (
    AlreadyResolvedError,
    InvalidResolutionError,
    ReviewRowNotFoundError,
    resolve_roster_link,
    resolve_zoom_attendee,
)
from lr.deep_mentoring.zoom_export_parser import DeepMentoringZoomParser

deep_mentoring_admin = require_role(ADMIN)

router = APIRouter(
    prefix="/deep-mentoring",
    tags=["deep-mentoring"],
    dependencies=[Depends(deep_mentoring_admin)],
)

_RESOLUTION_EXCEPTIONS = (ReviewRowNotFoundError, AlreadyResolvedError, InvalidResolutionError)


def _resolution_exception_status(exc: Exception) -> int:

    if isinstance(exc, ReviewRowNotFoundError):
        return 404
    if isinstance(exc, AlreadyResolvedError):
        return 409
    return 400  # InvalidResolutionError, ValueError (blank resolved_by)


@router.post(
    "/groups/{group_id}/sessions/{sequence_number}/attendance",
    response_model=DeepMentoringAttendanceImportOut,
)
def upload_attendance(
    file: UploadFile,
    group_id: int = PathParam(..., gt=0),
    sequence_number: int = PathParam(..., gt=0),
    user: CurrentUser = Depends(deep_mentoring_admin),
    db: Session = Depends(get_db),
):

    try:

        zoom_df = DeepMentoringZoomParser.load(file.file)

        result = import_attendance(
            db, group_id, sequence_number, zoom_df, file.filename,
            imported_by=user.email,
        )

    except GroupNotFoundError as exc:

        raise HTTPException(status_code=404, detail=str(exc))

    except ValueError as exc:

        raise HTTPException(status_code=400, detail=str(exc))

    return result


@router.get("/groups", response_model=list[DeepMentoringGroupOut])
def list_groups(db: Session = Depends(get_db)):

    groups = db.execute(
        select(Group)
        .where(Group.external_system == EXTERNAL_SYSTEM_DEEP_MENTORING)
        .order_by(Group.name)
    ).scalars().all()

    return groups


@router.get("/review/sessions", response_model=list[ReviewSessionSummaryOut])
def review_sessions(db: Session = Depends(get_db)):
    """
    Every (group, session) that has at least one open zoom_attendee
    review row, so the portal can offer a picker instead of ever
    asking a reviewer to type a database session id (see
    session_review() below - the id in that route's path is an
    implementation detail the frontend resolves through this list
    or through the upload result, never by hand).
    """

    counts = db.execute(
        select(
            DeepMentoringReviewQueue.scheduled_session_id,
            func.count(DeepMentoringReviewQueue.id),
        )
        .where(
            DeepMentoringReviewQueue.kind == "zoom_attendee",
            DeepMentoringReviewQueue.resolved_at.is_(None),
        )
        .group_by(DeepMentoringReviewQueue.scheduled_session_id)
    ).all()

    if not counts:
        return []

    session_ids = [session_id for session_id, _ in counts]

    sessions_by_id = {
        session.id: session
        for session in db.execute(
            select(ScheduledSession).where(ScheduledSession.id.in_(session_ids))
        ).scalars()
        if session.group_id is not None
    }

    group_ids = {session.group_id for session in sessions_by_id.values()}

    groups_by_id = {
        group.id: group
        for group in db.execute(select(Group).where(Group.id.in_(group_ids))).scalars()
    } if group_ids else {}

    summaries = [
        {
            "session_id": session_id,
            "group_id": sessions_by_id[session_id].group_id,
            "group_name": groups_by_id[sessions_by_id[session_id].group_id].name,
            "sequence_number": sessions_by_id[session_id].sequence_number,
            "open_count": open_count,
        }
        for session_id, open_count in counts
        if session_id in sessions_by_id
    ]

    summaries.sort(key=lambda summary: (summary["group_name"], summary["sequence_number"]))

    return summaries


@router.get("/sessions/{session_id}/review", response_model=list[ZoomAttendeeReviewOut])
def session_review(session_id: int = PathParam(..., gt=0), db: Session = Depends(get_db)):

    session_row = db.get(ScheduledSession, session_id)

    if session_row is None or session_row.group_id is None:
        raise HTTPException(status_code=404, detail=f"No Deep Mentoring session with id {session_id}.")

    group = db.get(Group, session_row.group_id)

    rows = db.execute(
        select(DeepMentoringReviewQueue).where(
            DeepMentoringReviewQueue.scheduled_session_id == session_id,
            DeepMentoringReviewQueue.kind == "zoom_attendee",
            DeepMentoringReviewQueue.resolved_at.is_(None),
        ).order_by(DeepMentoringReviewQueue.id)
    ).scalars().all()

    return [
        {
            "id": row.id, "group_id": group.id, "group_name": group.name,
            "session_id": session_id, "sequence_number": session_row.sequence_number,
            "raw_name": row.raw_name, "raw_email": row.raw_email,
            "minutes": row.minutes, "reason": row.reason,
            "candidates": row.candidates or [],
        }
        for row in rows
    ]


@router.post(
    "/review/zoom-attendee/{review_id}/resolve",
    response_model=ReviewResolutionOut,
)
def resolve_zoom_attendee_review(
    body: ResolveZoomAttendeeRequest,
    review_id: int = PathParam(..., gt=0),
    user: CurrentUser = Depends(deep_mentoring_admin),
    db: Session = Depends(get_db),
):

    try:

        row = resolve_zoom_attendee(
            db, review_id, body.action, body.assigned_email, user.email,
        )

    except _RESOLUTION_EXCEPTIONS as exc:

        raise HTTPException(status_code=_resolution_exception_status(exc), detail=str(exc))

    except ValueError as exc:

        raise HTTPException(status_code=400, detail=str(exc))

    return {
        "id": row.id, "resolved_at": row.resolved_at.isoformat(),
        "resolved_by": row.resolved_by, "resolution": row.resolution,
    }


@router.get("/roster-links/review", response_model=list[RosterLinkReviewOut])
def roster_link_review(db: Session = Depends(get_db)):

    rows = db.execute(
        select(DeepMentoringReviewQueue).where(
            DeepMentoringReviewQueue.kind == "roster_link",
            DeepMentoringReviewQueue.resolved_at.is_(None),
        ).order_by(DeepMentoringReviewQueue.id)
    ).scalars().all()

    group_ids = {row.group_id for row in rows}
    groups_by_id = {
        group.id: group
        for group in db.execute(select(Group).where(Group.id.in_(group_ids))).scalars()
    } if group_ids else {}

    return [
        {
            "id": row.id, "group_id": row.group_id,
            "group_name": groups_by_id[row.group_id].name,
            "raw_name": row.raw_name, "raw_email": row.raw_email,
            "reason": row.reason, "candidates": row.candidates or [],
        }
        for row in rows
    ]


@router.post(
    "/review/roster-link/{review_id}/resolve",
    response_model=ReviewResolutionOut,
)
def resolve_roster_link_review(
    body: ResolveRosterLinkRequest,
    review_id: int = PathParam(..., gt=0),
    user: CurrentUser = Depends(deep_mentoring_admin),
    db: Session = Depends(get_db),
):

    try:

        row = resolve_roster_link(
            db, review_id, body.action, body.participant_email, user.email,
        )

    except _RESOLUTION_EXCEPTIONS as exc:

        raise HTTPException(status_code=_resolution_exception_status(exc), detail=str(exc))

    except ValueError as exc:

        raise HTTPException(status_code=400, detail=str(exc))

    return {
        "id": row.id, "resolved_at": row.resolved_at.isoformat(),
        "resolved_by": row.resolved_by, "resolution": row.resolution,
    }


@router.get("/workbook")
def download_workbook(db: Session = Depends(get_db)):
    """
    Builds the workbook fresh from the database on every call
    (lr/deep_mentoring/db_workbook_export.py) into a temp file,
    serves it, then deletes it - nothing is kept on disk between
    requests. That includes a failed export: the temp file is
    created before export_workbook() runs, so it is removed here if
    the export raises, not only after a successful download.
    """

    handle = tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False)
    handle.close()
    output_path = Path(handle.name)

    try:
        export_workbook(db, output_path)
    except BaseException:
        output_path.unlink(missing_ok=True)
        raise

    return FileResponse(
        path=output_path,
        filename="Deep_Mentoring_Attendance.xlsx",
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        background=BackgroundTask(output_path.unlink, missing_ok=True),
    )
