
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from lr.api.dependencies import get_db, PaginationParams
from lr.api.auth import CurrentUser, get_current_user, require_role
from lr.api.schemas.common import Page
from lr.api.schemas.reporting_cycle import (
    RegenerateResultOut,
    ReportingCycleOut,
    ReportingCycleSnapshotEventOut,
    SnapshotReplacementResultOut,
    SnapshotResetRequest,
)
from lr.api.services import reporting_cycle_service
from lr.db.roster_snapshot import SnapshotLifecycleError

router = APIRouter(
    prefix="/reporting-cycles",
    tags=["reporting-cycles"],
    dependencies=[Depends(require_role("admin"))],
)


@router.get("", response_model=Page[ReportingCycleOut])
def list_reporting_cycles(
    pagination: PaginationParams = Depends(), db: Session = Depends(get_db)
):

    items, total = reporting_cycle_service.list_reporting_cycles(
        db, pagination.page, pagination.page_size
    )

    return Page.build(items, total, pagination.page, pagination.page_size)


@router.get("/{cycle_id}", response_model=ReportingCycleOut)
def get_reporting_cycle(cycle_id: int, db: Session = Depends(get_db)):

    cycle = reporting_cycle_service.get_reporting_cycle(db, cycle_id)

    if cycle is None:
        raise HTTPException(status_code=404, detail="Reporting cycle not found")

    return cycle


@router.get("/{cycle_id}/download")
def download_reporting_cycle(cycle_id: int, db: Session = Depends(get_db)):
    """
    Streams this cycle's Excel workbook - the same file `python
    main.py`/`--batch` produces. If it's missing from data/output
    (Render wipes the disk on every deploy), a cycle with a frozen
    roster snapshot is rebuilt from the database first, exactly as
    Regenerate does. 404s, saying why, if the cycle has no report
    yet or its report can't be rebuilt (the pre-snapshot June-August
    2026 cycles).
    """

    cycle = reporting_cycle_service.get_reporting_cycle_orm(db, cycle_id)

    if cycle is None:
        raise HTTPException(status_code=404, detail="Reporting cycle not found")

    try:
        file_path = reporting_cycle_service.report_file_for_download(db, cycle)
    except reporting_cycle_service.ReportUnavailableError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    return FileResponse(
        path=file_path,
        filename=cycle.output_filename,
        media_type=(
            "application/vnd.openxmlformats-officedocument"
            ".spreadsheetml.sheet"
        ),
    )


@router.get(
    "/{cycle_id}/snapshot-events", response_model=list[ReportingCycleSnapshotEventOut]
)
def list_snapshot_events(cycle_id: int, db: Session = Depends(get_db)):
    """
    Full capture/reset history for a cycle's roster snapshot,
    newest first - the audit trail behind the "Snapshot history"
    view (who captured/reset which version, when, and why).
    """

    if reporting_cycle_service.get_reporting_cycle_orm(db, cycle_id) is None:
        raise HTTPException(status_code=404, detail="Reporting cycle not found")

    return reporting_cycle_service.list_cycle_snapshot_events(db, cycle_id)


@router.post(
    "/{cycle_id}/reset-snapshot",
    status_code=204,
    dependencies=[Depends(require_role("admin"))],
)
def reset_snapshot(
    cycle_id: int,
    request: SnapshotResetRequest,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """
    Admin-only: marks the cycle's current frozen snapshot as no
    longer trusted, recording who and why. Does NOT delete the
    invalidated snapshot's rows (they remain the historical
    record) and does NOT capture a replacement - see
    /capture-replacement-snapshot. The cycle cannot be generated
    or regenerated again until a replacement is explicitly
    captured.
    """

    if reporting_cycle_service.get_reporting_cycle_orm(db, cycle_id) is None:
        raise HTTPException(status_code=404, detail="Reporting cycle not found")

    try:
        reporting_cycle_service.reset_cycle_snapshot(
            db, cycle_id, actor=user.email, reason=request.reason
        )
    except SnapshotLifecycleError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post(
    "/{cycle_id}/capture-replacement-snapshot",
    response_model=SnapshotReplacementResultOut,
    dependencies=[Depends(require_role("admin"))],
)
def capture_replacement_snapshot(
    cycle_id: int,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """
    Admin-only: captures a brand new snapshot version from the
    live roster right now, and makes it the cycle's authoritative
    one again. Only valid for a cycle an admin has just reset
    (snapshot_status == "invalidated") - never a way to recapture
    an already-fine "frozen" snapshot, and never how a cycle gets
    its very first snapshot (that happens automatically).
    """

    if reporting_cycle_service.get_reporting_cycle_orm(db, cycle_id) is None:
        raise HTTPException(status_code=404, detail="Reporting cycle not found")

    try:
        participant_count = reporting_cycle_service.capture_cycle_replacement_snapshot(
            db, cycle_id, actor=user.email
        )
    except SnapshotLifecycleError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    cycle = reporting_cycle_service.get_reporting_cycle_orm(db, cycle_id)

    return {
        "snapshot_version": cycle.latest_snapshot_version,
        "participant_count": participant_count,
    }


@router.post(
    "/{cycle_id}/regenerate",
    response_model=RegenerateResultOut,
    dependencies=[Depends(require_role("admin"))],
)
def regenerate_reporting_cycle(cycle_id: int, db: Session = Depends(get_db)):
    """
    Admin-only: rebuilds this cycle's entire workbook from its
    CURRENT frozen snapshot and every AttendanceRecord already
    stored for it - no new file needs to arrive. This is what
    turns a captured replacement snapshot (see
    /capture-replacement-snapshot) into an actual corrected Excel
    deliverable, not just a corrected database record.

    Refuses (409, not a silent fallback) a cycle whose snapshot
    is invalidated, was never captured (including every
    grandfathered pre-feature cycle), or has never been generated
    at all - see reporting_cycle_service.regenerate_cycle_report()
    and lr/exporters/snapshot_report.py:regenerate_cycle() for
    exactly why none of those cases can be handled here.
    """

    if reporting_cycle_service.get_reporting_cycle_orm(db, cycle_id) is None:
        raise HTTPException(status_code=404, detail="Reporting cycle not found")

    try:
        return reporting_cycle_service.regenerate_cycle_report(db, cycle_id)
    except (SnapshotLifecycleError, ValueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc))
