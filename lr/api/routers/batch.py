from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from sqlalchemy.orm import Session

from lr.api.dependencies import get_db, PaginationParams
from lr.api.auth import get_current_user, require_role
from lr.api.schemas.common import Page
from lr.api.schemas.batch import (
    BatchRunOut,
    BatchRunDetailOut,
    FileProcessResultOut,
    BatchUploadResultOut,
)
from lr.api.services import batch_service, file_processing_service
from lr.api.services.file_processing_service import UnsupportedFileTypeError

router = APIRouter(
    prefix="/batch", tags=["batch"], dependencies=[Depends(get_current_user)]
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
async def process_file(file: UploadFile = File(...)):
    """
    Runs one uploaded Zoom/LMS file through the existing CLI
    pipeline (main.py) - see file_processing_service for what
    that actually does. Not a substitute for --batch: this is
    one file per request, useful for a frontend's "drop a file
    here" flow rather than a whole month's folder at once.
    """

    content = await file.read()

    try:

        return file_processing_service.process_uploaded_file(
            file.filename, content
        )

    except UnsupportedFileTypeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post(
    "/files/process-batch",
    response_model=BatchUploadResultOut,
    dependencies=[Depends(require_role("admin"))],
)
async def process_file_batch(files: list[UploadFile] = File(...)):
    """
    Multi-file equivalent of /batch/files/process - the API's
    version of `python main.py --batch <folder>`. Files are
    processed in the same Zoom-before-LMS order and isolated
    the same way (one bad file doesn't stop the rest); see
    file_processing_service.process_uploaded_batch().
    """

    if not files:
        raise HTTPException(status_code=400, detail="No files provided")

    payload = [(f.filename, await f.read()) for f in files]

    results, reporting_cycles = file_processing_service.process_uploaded_batch(payload)

    succeeded = sum(1 for r in results if r["status"] == "success")

    return {
        "results": results,
        "succeeded": succeeded,
        "needs_attention": len(results) - succeeded,
        "reporting_cycles": reporting_cycles,
    }
