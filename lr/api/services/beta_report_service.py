"""
=========================================================
Learning Report Automation

Module:
    beta_report_service.py

Purpose:
    Backend for the "Roster Snapshots (Beta)" dashboard page (see
    ROSTER_SNAPSHOTS.md Phase 4). Wired ONLY to the sandbox
    session and to files under a beta-only subdirectory -
    everything here is deliberately structured so it cannot reach
    production data, mirroring lr/api/routers/beta.py's existing
    participant/company routes.

    "Upload" here is a plain `email,minutes` CSV, not a real
    Zoom/LMS export. That's a deliberate scope decision: the
    thing this phase needs to prove out is the roster-snapshot
    mechanism end to end (a cycle's roster freezes, a later cycle
    correctly excludes someone deactivated in between, Regenerate
    rebuilds a cycle from nothing but the database) - not
    reimplement Zoom/LMS parsing a second time against sandbox
    data that could never match a real export's shape anyway.
    generate_from_snapshot() itself is completely real - the same
    function Phase 5 will point the live pipeline at.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import csv
import io
from pathlib import Path

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from config.settings import MASTER_DIR, OUTPUT_DIR
from lr.api.services import reporting_cycle_service
from lr.core.logger import Logger
from lr.db import write_path
from lr.db.models import Company, Participant, ReportingCycle, Technology
from lr.db.roster_snapshot import capture_snapshot
from lr.db.sandbox_seed import seed_sandbox
from lr.exporters.learning_report import LearningReport
from lr.exporters.snapshot_report import (
    ensure_slim_template as _ensure_slim_template,
    generate_from_snapshot,
    regenerate_cycle,
)

REAL_TEMPLATE_PATH = MASTER_DIR / "Company_Layout_Template.xlsx"

# Never a subdirectory production's own template/output code ever
# reads from or writes to - see lr/reports, lr/exporters,
# lr/db/roster_sync.py, none of which reference "beta" anywhere.
BETA_SLIM_TEMPLATE_PATH = MASTER_DIR / "Company_Layout_Template.beta_slim.xlsx"
BETA_OUTPUT_DIR = OUTPUT_DIR / "beta"

BETA_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

_EMPTY_EMAIL_DF = pd.DataFrame(columns=["email"])
_EMPTY_REVIEW_DF = pd.DataFrame(columns=["zoom_email", "candidate_email"])
_EMPTY_CORRECTED_DF = pd.DataFrame(columns=["registered_email"])


class BetaUploadError(Exception):
    """Wraps a bad request (never a server-side bug) - the route
    turns this into a 400."""


def ensure_slim_template() -> Path:
    """
    Builds the beta layout-only template once, lazily - thin
    wrapper over the shared snapshot_report.ensure_slim_template(),
    pinned to the beta-only source/dest pair so nothing here can
    ever be pointed at the real production slim template by
    mistake. NEVER modifies REAL_TEMPLATE_PATH - slim_template()
    always copies source to dest before editing (see its own
    docstring and tests/test_snapshot_report.py's hash-based
    proof).
    """

    return _ensure_slim_template(REAL_TEMPLATE_PATH, BETA_SLIM_TEMPLATE_PATH)


def reset_sandbox() -> None:
    """Wipes and reseeds the sandbox database - lets a click-
    through test (or a person exploring the page) start from a
    known state on demand rather than accumulating cruft forever."""

    seed_sandbox()


def _active_participants(db: Session) -> dict[str, Participant]:
    return {
        participant.email.strip().lower(): participant
        for participant in db.execute(
            select(Participant).where(Participant.is_active == True)  # noqa: E712
        ).scalars()
    }


def _parse_attendance_csv(
    db: Session, csv_content: bytes, participants_by_email: dict[str, Participant]
) -> tuple[pd.DataFrame, list[str]]:
    """
    Turns an `email,minutes` CSV into the (email, attendance_
    minutes, company) dataframe shape
    LearningReport.apply_attendance_updates() already expects -
    the exact same shape build_attendance_lookup() and the
    companies-loop in generate()/generate_from_snapshot() read.

    Any email that isn't an active, non-SPOC sandbox participant
    is skipped rather than failing the whole upload - returned
    separately so the caller can tell the user which rows didn't
    match anything, the same spirit as a real file's unmatched-
    attendee handling (though this deliberately doesn't build a
    full reconciliation queue for the beta CSV - out of scope,
    see module docstring).
    """

    try:
        text = csv_content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise BetaUploadError("File isn't readable as text - expected a CSV")

    reader = csv.DictReader(io.StringIO(text))
    fieldnames = {
        (name or "").strip().lower() for name in (reader.fieldnames or [])
    }

    if not {"email", "minutes"}.issubset(fieldnames):
        raise BetaUploadError(
            "CSV must have 'email' and 'minutes' columns"
        )

    companies_by_id = {
        company.id: company for company in db.execute(select(Company)).scalars()
    }

    rows = []
    unmatched: list[str] = []

    for raw_row in reader:

        normalized = {
            (key or "").strip().lower(): value for key, value in raw_row.items()
        }

        email = (normalized.get("email") or "").strip().lower()

        if not email:
            continue

        participant = participants_by_email.get(email)

        if participant is None or not participant.is_active or participant.is_spoc:
            unmatched.append(email)
            continue

        try:
            minutes = int(float((normalized.get("minutes") or "0").strip()))
        except ValueError:
            unmatched.append(email)
            continue

        company = companies_by_id.get(participant.company_id)

        rows.append({
            "email": email,
            "attendance_minutes": minutes,
            "company": company.name if company else "",
        })

    columns = ["email", "attendance_minutes", "company"]
    return pd.DataFrame(rows, columns=columns), unmatched


def upload_attendance(
    db: Session,
    cohort: str,
    phase: str,
    month: str,
    year: str,
    technology_id: int,
    csv_content: bytes,
) -> dict:
    """
    The beta page's "Upload" action: parses the CSV, gets/creates
    the reporting cycle, and calls generate_from_snapshot() - the
    real Phase 2 function, unmodified - then write_path.write_
    attendance() - the real, unmodified function main.py's live
    pipeline already uses to persist AttendanceRecord rows, in
    the same order main.py calls them (Excel first, then the
    database). Without this second call, Regenerate would always
    find zero AttendanceRecords for a beta cycle and rebuild an
    empty workbook - the Excel file and the database would each
    tell a different story, exactly the split this whole feature
    exists to prevent. Returns a summary the frontend can render
    directly.
    """

    technology = db.get(Technology, technology_id)

    if technology is None:
        raise BetaUploadError("Unknown technology")

    active_participants = _active_participants(db)

    final_attendance_df, unmatched_emails = _parse_attendance_csv(
        db, csv_content, active_participants
    )

    if final_attendance_df.empty:
        raise BetaUploadError(
            "No rows matched an active sandbox participant - nothing to process"
        )

    cycle, _is_new_cycle = write_path.get_or_create_reporting_cycle(
        db, cohort=cohort, phase=phase, month=month, year=year
    )

    # Resolved BEFORE generation, same as the live pipeline after
    # cutover: this cycle's snapshot is what decides who's on the
    # roster from here on, not the live participant table.
    # capture_snapshot() is idempotent and there's no grandfather
    # concept in the sandbox (every beta cycle post-dates this
    # feature by construction), so it's always safe to call
    # unconditionally here, unlike main.py's is_new_cycle gate.
    roster_snapshot = capture_snapshot(db, cycle.id)
    snapshot_participant_ids = {row.participant_id for row in roster_snapshot}

    output_filename = f"beta/BETA_{LearningReport.build_output_filename(cycle)}"
    output_path = OUTPUT_DIR / output_filename

    slim_path = ensure_slim_template()

    processed, skipped = generate_from_snapshot(
        db,
        cycle.id,
        slim_path,
        output_path,
        final_attendance_df=final_attendance_df,
        review_candidates_df=_EMPTY_REVIEW_DF,
        ignored_df=_EMPTY_EMAIL_DF,
        suggestions_df=_EMPTY_CORRECTED_DF,
        technology=technology.name,
    )

    write_path.set_reporting_cycle_output_filename(db, cycle, output_filename)

    # participant_df scoped to this cycle's SNAPSHOT, not every
    # currently-active participant - otherwise write_attendance()
    # would create an AttendanceRecord for someone with no
    # ReportingCycleParticipant row in this cycle (e.g. added to the
    # roster after this cycle's snapshot froze), a mismatch between
    # the two tables that would defeat the point of freezing a
    # roster in the first place. capture_snapshot() already excludes
    # SPOCs entirely (same as it excludes inactive participants), so
    # they're never in snapshot_participant_ids and never get an
    # AttendanceRecord here either - consistent with SPOCs already
    # being excluded from every Excel row and every analytics query
    # (analytics_service filters Participant.is_spoc directly, never
    # relying on an AttendanceRecord existing for them). No separate
    # ignored_df folding is needed for that reason: there's nothing
    # left to fold in.
    participant_df = pd.DataFrame(
        [
            {"email": email, "participant_id": participant.id}
            for email, participant in active_participants.items()
            if participant.id in snapshot_participant_ids
        ]
    )

    technology_lookup = write_path.build_technology_lookup(db)

    write_path.write_attendance(
        db,
        participant_df=participant_df,
        final_attendance_df=final_attendance_df,
        review_candidates_df=_EMPTY_REVIEW_DF,
        ignored_df=_EMPTY_EMAIL_DF,
        suggestions_df=_EMPTY_CORRECTED_DF,
        technology_name=technology.name,
        technology_lookup=technology_lookup,
        reporting_cycle=cycle,
        batch_run_file=None,
    )

    Logger.success(
        f"Beta upload: reporting_cycle_id={cycle.id}, "
        f"{len(final_attendance_df)} matched, {len(unmatched_emails)} unmatched"
    )

    return {
        "reporting_cycle": reporting_cycle_service.get_reporting_cycle(db, cycle.id),
        "processed_companies": [name for name, _ in processed],
        "skipped_companies": [
            {"company": name, "reason": reason} for name, reason in skipped
        ],
        "matched_count": len(final_attendance_df),
        "unmatched_emails": unmatched_emails,
    }


def regenerate(db: Session, cycle_id: int) -> dict:
    """The beta page's "Regenerate" action - rebuilds a cycle's
    workbook purely from the database, no CSV involved."""

    cycle = db.get(ReportingCycle, cycle_id)

    if cycle is None:
        raise BetaUploadError("Reporting cycle not found")

    if not cycle.output_filename:
        raise BetaUploadError(
            "This cycle has never been generated - upload attendance for it first"
        )

    output_path = OUTPUT_DIR / cycle.output_filename
    slim_path = ensure_slim_template()

    return regenerate_cycle(db, cycle.id, slim_path, output_path)
