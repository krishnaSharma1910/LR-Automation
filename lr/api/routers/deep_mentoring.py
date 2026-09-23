"""
=========================================================
Learning Report Automation

Module:
    lr/api/routers/deep_mentoring.py

Purpose:
    Deep Mentoring Phase 2's admin-only attendance-upload endpoint.
    Matches an uploaded Zoom export against one (group, session) and
    writes real attendance (lr/deep_mentoring/attendance_import.py).
    Never creates a group - groups come from db_import.py's roster
    import, run separately (see DEEP_MENTORING.md); this endpoint
    404s on an unknown or non-Deep-Mentoring group_id.

    resolutions.csv isn't read here: that file lives under
    data/deep_mentoring/ on Krishna's machine, not on a deployed
    server, and doesn't belong in a request path. A previously
    unresolved Zoom attendee stays unresolved across a re-upload
    until the portal's review-resolution flow exists (step (c)) -
    this endpoint always runs with no resolutions applied, same
    "before review" numbers Phase 1's acceptance run reported.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from fastapi import APIRouter, Depends, HTTPException, Path, UploadFile
from sqlalchemy.orm import Session

from lr.api.auth import CurrentUser, require_role
from lr.api.dependencies import get_db
from lr.api.schemas.deep_mentoring import DeepMentoringAttendanceImportOut
from lr.core.roles import ADMIN
from lr.deep_mentoring.attendance_import import GroupNotFoundError, import_attendance
from lr.deep_mentoring.zoom_export_parser import DeepMentoringZoomParser

deep_mentoring_admin = require_role(ADMIN)

router = APIRouter(
    prefix="/deep-mentoring",
    tags=["deep-mentoring"],
    dependencies=[Depends(deep_mentoring_admin)],
)


@router.post(
    "/groups/{group_id}/sessions/{sequence_number}/attendance",
    response_model=DeepMentoringAttendanceImportOut,
)
def upload_attendance(
    file: UploadFile,
    group_id: int = Path(..., gt=0),
    sequence_number: int = Path(..., gt=0),
    user: CurrentUser = Depends(deep_mentoring_admin),
    db: Session = Depends(get_db),
):

    try:

        zoom_df = DeepMentoringZoomParser.load(file.file)

        result = import_attendance(
            db, group_id, sequence_number, zoom_df, file.filename,
            resolutions={}, imported_by=user.email,
        )

    except GroupNotFoundError as exc:

        raise HTTPException(status_code=404, detail=str(exc))

    except ValueError as exc:

        raise HTTPException(status_code=400, detail=str(exc))

    return result
