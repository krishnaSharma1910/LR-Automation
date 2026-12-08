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
    .csv/.xlsx, stored under generated names (the client's
    filename is only ever a display label), staged under a
    dedicated upload directory (not INPUT_DIR, which is the
    manual CLI drop-in spot - keeping them separate avoids an
    API upload colliding with someone using the CLI by hand at
    the same time), and the staged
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
from lr.api.upload_limits import (
    check_xlsx_archive,
    display_name,
    upload_suffix,
)
from lr.db.session import get_session
from lr.db.models import BatchRun, BatchRunFile, ReportingCycle

ALLOWED_SUFFIXES = {".csv", ".xlsx"}


class UnsupportedFileTypeError(Exception):
    pass


class UnknownLmsReportError(Exception):
    """The report chosen for the LMS file doesn't exist. Refused
    before anything is processed."""


class DuplicateUploadNameError(Exception):
    """Two files in one batch share a display name. Refused, not
    resolved: which of the two should count is the uploader's
    decision, not something to settle by sort order."""


def _stage_path(directory: Path, suffix: str, rank: int = 0) -> Path:
    """
    Where an upload is written: a generated name inside `directory`,
    never anything derived from the client's filename (F1 in
    REVIEW_2026-09.md). The rank prefix keeps a batch's files in the
    same order the pipeline used to see them - sorted by their
    original name - since run_batch() sorts what it finds on disk.
    """

    path = directory / f"{rank:04d}_{uuid.uuid4().hex}{suffix}"

    # Belt and braces: a generated name can't escape, but this is
    # the one line that decides where client bytes land.
    if path.resolve().parent != directory.resolve():
        raise RuntimeError(f"Refusing to stage an upload outside {directory}")

    return path


def _check_spreadsheet(path: Path, label: str) -> None:

    if path.suffix == ".xlsx":
        check_xlsx_archive(path, label)


def process_uploaded_file(filename: str, content: bytes) -> dict:
    """
    Raises UnsupportedFileTypeError for a non-.csv/.xlsx upload, and
    UnsafeSpreadsheetError for an .xlsx that isn't a valid archive or
    would decompress past the configured limit - both before the
    pipeline opens it.
    """

    name = display_name(filename)
    suffix = upload_suffix(filename)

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

    staging_path = _stage_path(UPLOAD_DIR, suffix)

    try:

        staging_path.write_bytes(content)

        _check_spreadsheet(staging_path, name)

        report_type = pipeline.detect_report_type(staging_path)

        if report_type == "zoom":

            try:
                succeeded, output_path = pipeline.process_zoom_report(staging_path)
            except pipeline.FileSkipped as exc:
                return {
                    "file_name": name,
                    "detected_type": report_type,
                    "status": "skipped",
                    "detail": str(exc),
                    "output_path": None,
                }

        elif report_type == "lms":

            succeeded = pipeline.process_lms_report(staging_path)
            output_path = None

        else:

            return {
                "file_name": name,
                "detected_type": "unknown",
                "status": "skipped",
                "detail": (
                    "Doesn't look like a Zoom report or an LMS export"
                ),
                "output_path": None,
            }

        return {
            "file_name": name,
            "detected_type": report_type,
            "status": "success" if succeeded else "skipped",
            "detail": None if succeeded else "See server log for reason",
            "output_path": str(output_path) if output_path else None,
        }

    finally:

        staging_path.unlink(missing_ok=True)


def _refuse_duplicate_names(filenames: list[str | None]) -> None:
    """
    Before PR #1's generated staging names, two same-named uploads
    were written to the same path and the second silently replaced
    the first, so only one was ever processed. With unique staged
    names both would now reach the pipeline. Attendance rows are
    upserts per (participant, technology, cycle), so a repeated
    file cannot add minutes twice - but two DIFFERENT files with
    one name would still be processed in sort order with the later
    one silently winning, and each would get its own batch-history
    row. Compared on the display name (path stripped) and
    case-insensitively, since a Windows upload of Report.csv and
    report.csv is the same mistake.
    """

    seen = set()
    duplicates = []

    for filename in filenames:

        name = display_name(filename)
        key = name.casefold()

        if key in seen and name not in duplicates:
            duplicates.append(name)

        seen.add(key)

    if duplicates:
        raise DuplicateUploadNameError(
            "Two or more files in this batch share a name: "
            + ", ".join(duplicates)
            + ". Rename or remove the extra copies and upload again - "
            "nothing was processed."
        )


def process_uploaded_batch(
    files: list[tuple[str, bytes]], lms_reporting_cycle_id: int | None = None
) -> tuple[list[dict], list[dict]]:
    """
    The multi-file equivalent of process_uploaded_file() -
    stages every uploaded file into its own fresh directory
    and calls main.run_batch() on it directly, so a batch
    submitted through the API goes through the EXACT same
    ordering (Zoom files before LMS), per-file isolation, and
    BatchRun/BatchRunFile history as `python main.py --batch`
    does from the CLI. Nothing about batch processing is
    reimplemented here - only the staging/cleanup around it.

    Every file is stored under a generated name (see
    _stage_path()); run_batch() is handed the original names
    separately, so results and batch history still show what
    the user uploaded.

    Unsupported file types are skipped up front (mirrors
    run_batch()'s own "unrecognized file type" handling) rather
    than failing the whole request over one bad file. An unsafe
    .xlsx is different: it raises UnsafeSpreadsheetError before
    anything in the batch is processed, so the whole upload is
    refused with nothing half-done.

    Returns (per-file results, reporting cycles this batch
    actually wrote to) - the second part is what lets the
    frontend offer a download right after processing instead of
    making the user go find it on the Reports page.
    """

    import main as pipeline

    _refuse_duplicate_names([filename for filename, _ in files])

    batch_dir = UPLOAD_DIR / f"batch_{uuid.uuid4().hex}"
    batch_dir.mkdir(parents=True, exist_ok=True)

    results = []

    try:

        display_names = {}

        named = sorted(
            ((display_name(filename), filename, content) for filename, content in files),
            key=lambda item: item[0],
        )

        for rank, (name, filename, content) in enumerate(named):

            suffix = upload_suffix(filename)

            if suffix not in ALLOWED_SUFFIXES:

                results.append({
                    "file": name,
                    "status": "skipped",
                    "detail": f"Unsupported file type '{suffix}'",
                })

                continue

            staged = _stage_path(batch_dir, suffix, rank)
            staged.write_bytes(content)
            display_names[staged.name] = name

        for staged_name, name in display_names.items():
            _check_spreadsheet(batch_dir / staged_name, name)

        if not display_names:
            return results, []

        # A report choice only matters for an LMS file: one left
        # selected on the Upload page is dropped for a Zoom-only
        # batch rather than refusing it over a report it never uses.
        if lms_reporting_cycle_id is not None:
            if any(
                pipeline.detect_report_type(batch_dir / staged_name) == "lms"
                for staged_name in display_names
            ):
                _refuse_unknown_cycle(lms_reporting_cycle_id)
            else:
                lms_reporting_cycle_id = None

        batch_results = pipeline.run_batch(
            batch_dir,
            display_names=display_names,
            lms_reporting_cycle_id=lms_reporting_cycle_id,
        )

        return (
            results + (batch_results or []),
            _reporting_cycles_touched(str(batch_dir)),
        )

    finally:

        shutil.rmtree(batch_dir, ignore_errors=True)


def _refuse_unknown_cycle(reporting_cycle_id: int) -> None:

    session = get_session()

    try:
        if session.get(ReportingCycle, reporting_cycle_id) is None:
            raise UnknownLmsReportError(
                f"No report with id {reporting_cycle_id} - pick the LMS "
                "file's report again. Nothing was processed."
            )
    finally:
        session.close()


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
