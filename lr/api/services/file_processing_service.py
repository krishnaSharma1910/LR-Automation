"""
=========================================================
Learning Report Automation

Module:
    file_processing_service.py

Purpose:
    Lets the API accept an uploaded Zoom/LMS file and run it
    through the SAME pipeline the CLI uses
    (main.detect_report_type / process_zoom_report /
    process_lms_report) - no processing logic is reimplemented
    here, only the plumbing to get an uploaded file onto disk
    long enough for that existing pipeline to read it.

    Deliberately restrictive about what it accepts: only
    .csv/.xlsx, staged under a dedicated upload directory (not
    INPUT_DIR, which is the manual CLI drop-in spot - keeping
    them separate avoids an API upload colliding with someone
    using the CLI by hand at the same time), and the staged
    file is always removed afterward, success or failure -
    nothing arbitrary is left sitting on disk from an upload.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import shutil
import uuid
from pathlib import Path

from sqlalchemy import select

from config.settings import UPLOAD_DIR
from lr.api.services import reporting_cycle_service
from lr.db.session import get_session
from lr.db.models import BatchRun, BatchRunFile, ReportingCycle

ALLOWED_SUFFIXES = {".csv", ".xlsx"}


class UnsupportedFileTypeError(Exception):
    pass


def process_uploaded_file(filename: str, content: bytes) -> dict:

    suffix = Path(filename).suffix.lower()

    if suffix not in ALLOWED_SUFFIXES:
        raise UnsupportedFileTypeError(
            f"Unsupported file type '{suffix}' - expected .csv or .xlsx"
        )

    # Imported here, not at module load time - main.py is a
    # top-level CLI script, not a package module, and importing
    # it eagerly would make this module fail to import in any
    # context that hasn't put the repo root on sys.path yet
    # (e.g. certain test runners). Deferring the import to
    # call-time keeps that concern local to this one function.
    import main as pipeline

    staging_path = UPLOAD_DIR / f"{uuid.uuid4().hex}_{filename}"
    staging_path.write_bytes(content)

    try:

        report_type = pipeline.detect_report_type(staging_path)

        if report_type == "zoom":

            succeeded, output_path = pipeline.process_zoom_report(staging_path)

        elif report_type == "lms":

            succeeded = pipeline.process_lms_report(staging_path)
            output_path = None

        else:

            return {
                "file_name": filename,
                "detected_type": "unknown",
                "status": "skipped",
                "detail": (
                    "Doesn't look like a Zoom report or an LMS export"
                ),
                "output_path": None,
            }

        return {
            "file_name": filename,
            "detected_type": report_type,
            "status": "success" if succeeded else "skipped",
            "detail": None if succeeded else "See server log for reason",
            "output_path": str(output_path) if output_path else None,
        }

    finally:

        staging_path.unlink(missing_ok=True)


def process_uploaded_batch(files: list[tuple[str, bytes]]) -> tuple[list[dict], list[dict]]:
    """
    The multi-file equivalent of process_uploaded_file() -
    stages every uploaded file into its own fresh directory
    and calls main.run_batch() on it directly, so a batch
    submitted through the API goes through the EXACT same
    ordering (Zoom files before LMS), per-file isolation, and
    BatchRun/BatchRunFile history as `python main.py --batch`
    does from the CLI. Nothing about batch processing is
    reimplemented here - only the staging/cleanup around it.

    Unsupported file types are skipped up front (mirrors
    run_batch()'s own "unrecognized file type" handling) rather
    than failing the whole request over one bad file.

    Returns (per-file results, reporting cycles this batch
    actually wrote to) - the second part is what lets the
    frontend offer a download right after processing instead of
    making the user go find it on the Reports page.
    """

    import main as pipeline

    batch_dir = UPLOAD_DIR / f"batch_{uuid.uuid4().hex}"
    batch_dir.mkdir(parents=True, exist_ok=True)

    results = []

    try:

        staged_any = False

        for filename, content in files:

            suffix = Path(filename).suffix.lower()

            if suffix not in ALLOWED_SUFFIXES:

                results.append({
                    "file": filename,
                    "status": "skipped",
                    "detail": f"Unsupported file type '{suffix}'",
                })

                continue

            (batch_dir / filename).write_bytes(content)
            staged_any = True

        if not staged_any:
            return results, []

        batch_results = pipeline.run_batch(batch_dir)

        return (
            results + (batch_results or []),
            _reporting_cycles_touched(str(batch_dir)),
        )

    finally:

        shutil.rmtree(batch_dir, ignore_errors=True)


def _reporting_cycles_touched(folder_path: str) -> list[dict]:
    """
    Every ReportingCycle this batch run actually wrote a
    successful file into, read back from the BatchRun/
    BatchRunFile history run_batch() itself already records -
    not tracked separately here, just queried after the fact.
    A fresh session, since run_batch() closes its own before
    returning.
    """

    session = get_session()

    try:

        batch_run = session.execute(
            select(BatchRun)
            .where(BatchRun.folder_path == folder_path)
            .order_by(BatchRun.id.desc())
        ).scalars().first()

        if batch_run is None:
            return []

        cycles = session.execute(
            select(ReportingCycle)
            .join(
                BatchRunFile,
                BatchRunFile.reporting_cycle_id == ReportingCycle.id,
            )
            .where(
                BatchRunFile.batch_run_id == batch_run.id,
                BatchRunFile.status == "success",
            )
            .distinct()
        ).scalars().all()

        # reporting_cycle_service.get_reporting_cycle() - not a
        # hand-rolled dict - so this carries the same snapshot_
        # status/snapshot_version/snapshot_participant_count fields
        # ReportingCycleOut now requires; a plain id/cohort/phase/
        # month/year/output_filename dict predates those fields and
        # fails response validation.
        return [
            reporting_cycle_service.get_reporting_cycle(session, cycle.id)
            for cycle in cycles
        ]

    finally:

        session.close()
