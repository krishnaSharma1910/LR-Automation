from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from lr.api.dependencies import get_db, PaginationParams
from lr.api.auth import require_role
from lr.api.schemas.common import Page
from lr.api.schemas.batch import (
    BatchRunOut,
    BatchRunDetailOut,
    FileProcessResultOut,
    BatchUploadResultOut,
)
from lr.api.services import batch_service, file_processing_service
from lr.api.services.file_processing_service import (
    DuplicateUploadNameError,
    UnknownLmsReportError,
    UnsupportedFileTypeError,
)
from lr.api.upload_limits import UnsafeSpreadsheetError

router = APIRouter(
    prefix="/batch", tags=["batch"], dependencies=[Depends(require_role("admin"))]
)


@router.get("/runs", response_model=Page[BatchRunOut])
def list_batch_runs(
    pagination: PaginationParams = Depends(), db: Session = Depends(get_db)
):

    items, total = batch_service.list_batch_runs(
        db, pagination.page, pagination.page_size
    )

    return Page.build(items, total, pagination.page, pagination.page_size)


@router.get("/runs/{batch_run_id}", response_model=BatchRunDetailOut)
def get_batch_run(batch_run_id: int, db: Session = Depends(get_db)):

    batch_run = batch_service.get_batch_run(db, batch_run_id)

    if batch_run is None:
        raise HTTPException(status_code=404, detail="Batch run not found")

    return batch_run


@router.post(
    "/files/process",
    response_model=FileProcessResultOut,
    dependencies=[Depends(require_role("admin"))],
)
def process_file(file: UploadFile = File(...)):
    """
    Runs one uploaded Zoom/LMS file through the existing CLI
    pipeline (main.py) - see file_processing_service for what
    that actually does. Not a substitute for --batch: this is
    one file per request, useful for a frontend's "drop a file
    here" flow rather than a whole month's folder at once.

    A plain `def`, not `async def`, on purpose - as is
    process_file_batch below: the pipeline is synchronous and can
    run for minutes, and FastAPI only moves a handler to its
    threadpool when it isn't a coroutine. As `async def` it ran
    on the event loop and every other request, /health included,
    waited for it (F10 in REVIEW_2026-09.md). The upload's size
    was already capped before this runs (UploadSizeLimitMiddleware
    in lr/api/upload_limits.py), so reading it whole is bounded.
    """

    content = file.file.read()

    try:

        return file_processing_service.process_uploaded_file(
            file.filename, content
        )

    except (UnsupportedFileTypeError, UnsafeSpreadsheetError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post(
    "/files/process-batch",
    response_model=BatchUploadResultOut,
    dependencies=[Depends(require_role("admin"))],
)
def process_file_batch(
    files: list[UploadFile] = File(...),
    lms_reporting_cycle_id: int | None = Form(None),
):
    """
    Multi-file equivalent of /batch/files/process - the API's
    version of `python main.py --batch <folder>`. Files are
    processed in the same Zoom-before-LMS order and isolated
    the same way (one bad file doesn't stop the rest); see
    file_processing_service.process_uploaded_batch().

    lms_reporting_cycle_id (optional) is the Upload page's "Report
    for LMS files" choice: the LMS export names no month, so this
    is how one is run on its own. Left out, LMS joins the report
    this upload's Zoom files went to, as before.
    """

    if not files:
        raise HTTPException(status_code=400, detail="No files provided")

    payload = [(f.filename, f.file.read()) for f in files]

    try:
        results, reporting_cycles = file_processing_service.process_uploaded_batch(
            payload, lms_reporting_cycle_id=lms_reporting_cycle_id
        )
    except (UnsafeSpreadsheetError, DuplicateUploadNameError, UnknownLmsReportError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    succeeded = sum(1 for r in results if r["status"] == "success")

    return {
        "results": results,
        "succeeded": succeeded,
        "needs_attention": len(results) - succeeded,
        "reporting_cycles": reporting_cycles,
    }
