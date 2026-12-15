"""
=========================================================
Learning Report Automation

Module:
    teams_attendance_service.py

Purpose:
    "Add attendance to report" for a Teams session: runs the
    attendance already fetched from Graph
    (graph_attendance_service.fetch_and_store_attendance) through the
    same pipeline a Zoom file goes through -
    main.run_reconciliation_and_report() - so it gets the same
    matching, review queue, attendance records, monthly report and
    batch history ("Teams attendance" on the dashboard). All or
    nothing, as for a Zoom file.

    Which report: the session's technology, cohort and phase (set on
    the Sessions page), with month, year and session date from its
    start time in India time - as a Zoom file's come from its Actual
    Start Time, so a technology that runs twice in a month gets two
    numbered columns either way.

    Before the pipeline, each Graph record is sorted:

    - Foundation staff (same Microsoft 365 tenant, or an
      @nasscomfoundation.org address when the tenant isn't known) and
      the session's trainers are left out - counted in the summary,
      never queued. Only attendees no registered participant matched
      are ever left out (see run_reconciliation_and_report()).
    - Guests with no email are queued for review by their Teams
      identity. Zero-minute guests, and staff guests, are only
      counted. A guest someone already approved is fed in under the
      approved participant's email, so adding the same session again
      keeps that credit.

    The run writes to a scratch copy; the real report is then rebuilt
    from the database (snapshot_report.regenerate_cycle), as the LMS
    picker does - every other technology's column stays, and a report
    Render wiped from disk comes back. A month that predates roster
    snapshots (June-August 2026) can't be rebuilt and is refused.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from lr.api.services.graph_attendance_service import (
    NoAttendanceDataError,
    SessionNotFoundError,
    _latest_raw_rows_per_report,
)
from lr.db import write_path
from lr.db.models import (
    Participant,
    ReportingCycle,
    ScheduledSession,
    Technology,
    UnmatchedAttendee,
)
from lr.metadata.metadata_parser import MONTH_NAMES
from lr.parsers.teams_parser import TeamsParser
from lr.processors.duplicate_handler import DuplicateHandler
from lr.rules.attendance_rules import (
    STAFF_REASON,
    TRAINER_REASON,
    is_staff_email,
)

DEFAULT_TIMEZONE = "Asia/Kolkata"

# BatchRun.folder_path for a Teams run - the dashboard shows these as
# "Teams attendance", and the Sessions page reads the last one back.
FOLDER_PREFIX = "teams-session:"


class SessionNotReadyError(Exception):
    """Something the session needs before its attendance can be added
    (a report link, a start time, fetched attendance) - the message
    says what."""


def folder_path_for(session_id: int) -> str:
    return f"{FOLDER_PREFIX}{session_id}"


def session_period(session_row: ScheduledSession) -> tuple[str, str, object]:
    """(month, year, session_date) from starts_at in the session's
    timezone (India time by default)."""

    starts_at = session_row.starts_at

    if starts_at.tzinfo is None:
        starts_at = starts_at.replace(tzinfo=timezone.utc)

    local = starts_at.astimezone(ZoneInfo(session_row.timezone or DEFAULT_TIMEZONE))

    return MONTH_NAMES[local.month - 1], str(local.year), local.date()


def _check_ready(db: Session, session_row: ScheduledSession) -> Technology:

    if session_row.group_id is not None:
        raise SessionNotReadyError(
            "This is a Deep Mentoring session - its attendance goes through "
            "the Deep Mentoring pages, not a monthly report."
        )

    missing = [
        label for label, value in (
            ("technology", session_row.technology_id),
            ("cohort", session_row.cohort),
            ("phase", session_row.phase),
        )
        if not value
    ]

    if missing:
        raise SessionNotReadyError(
            f"Set this session's {', '.join(missing)} first, so its attendance "
            f"has a report to go into."
        )

    if session_row.starts_at is None:
        raise SessionNotReadyError(
            "This session has no start time, so its month can't be worked out."
        )

    return db.get(Technology, session_row.technology_id)


def sort_records(records: list[dict], tenant_id: str, trainer_emails: set) -> dict:
    """
    Splits Graph attendance records (TeamsParser.records(), every
    report of the session) into what the pipeline gets and what is
    only counted:

    - attendance: records with an email, every one of them - the
      pipeline matches registered participants first;
    - excluded: {email: reason} for trainers and staff, applied by
      the pipeline only to attendees nobody matched;
    - guests: no-email attendees to queue, one per Teams identity,
      minutes summed across reports;
    - counts of guests only counted (zero minutes, staff, no
      identity at all).
    """

    tenant_id = (tenant_id or "").strip().lower()

    excluded = {}
    guests: dict[str, dict] = {}
    staff_guests = set()
    unidentifiable = 0

    for record in records:

        same_tenant = bool(tenant_id) and record["tenant_id"] == tenant_id

        if record["email"]:

            if record["email"] in trainer_emails:
                excluded[record["email"]] = TRAINER_REASON
            elif same_tenant or is_staff_email(record["email"]):
                excluded.setdefault(record["email"], STAFF_REASON)

            continue

        if not record["identity_id"]:
            unidentifiable += 1
            continue

        if same_tenant:
            staff_guests.add(record["identity_id"])
            continue

        guest = guests.setdefault(
            record["identity_id"],
            {"identity_id": record["identity_id"], "name": "", "minutes": 0, "records": []},
        )
        guest["name"] = guest["name"] or record["name"]
        guest["minutes"] += record["minutes"]
        guest["records"].append(record)

    attended = [guest for guest in guests.values() if guest["minutes"] > 0]

    return {
        "attendance": [record for record in records if record["email"]],
        "excluded": excluded,
        "guests": attended,
        "guests_zero_minutes": len(guests) - len(attended),
        "guests_staff": len(staff_guests),
        "guests_unidentifiable": unidentifiable,
    }


def _approved_guest_emails(
    db: Session, cohort, phase, month, year, technology_id, session_date
) -> dict:
    """{identity_id: participant email} for this session's guests
    someone already approved."""

    cycle = db.execute(
        select(ReportingCycle).where(
            ReportingCycle.cohort == cohort,
            ReportingCycle.phase == phase,
            ReportingCycle.month == month,
            ReportingCycle.year == year,
        )
    ).scalar_one_or_none()

    if cycle is None:
        return {}

    return {
        identity_id: email
        for identity_id, email in db.execute(
            select(UnmatchedAttendee.raw_identity_id, Participant.email)
            .join(Participant, Participant.id == UnmatchedAttendee.resolved_participant_id)
            .where(
                UnmatchedAttendee.reporting_cycle_id == cycle.id,
                UnmatchedAttendee.technology_id == technology_id,
                UnmatchedAttendee.session_date == session_date,
                UnmatchedAttendee.raw_email.is_(None),
                UnmatchedAttendee.review_status == "approved",
            )
        )
    }


def _existing_cycle(db: Session, cohort, phase, month, year) -> ReportingCycle | None:

    return db.execute(
        select(ReportingCycle).where(
            ReportingCycle.cohort == cohort,
            ReportingCycle.phase == phase,
            ReportingCycle.month == month,
            ReportingCycle.year == year,
        )
    ).scalar_one_or_none()


def apply_attendance(db: Session, session_id: int) -> dict:
    """Adds the session's fetched Teams attendance to its monthly
    report - see the module docstring. Returns the run's summary."""

    import main as pipeline

    from lr.db.roster_snapshot import SnapshotInvalidatedError
    from lr.exporters.learning_report import LearningReport
    from lr.exporters.snapshot_report import ensure_slim_template, regenerate_cycle

    session_row = db.get(ScheduledSession, session_id)

    if session_row is None:
        raise SessionNotFoundError(f"No session with id {session_id}")

    technology = _check_ready(db, session_row)

    raw_rows = _latest_raw_rows_per_report(db, session_id)

    if not raw_rows:
        raise NoAttendanceDataError(
            "No attendance fetched for this session yet - use Fetch attendance first."
        )

    cohort, phase = session_row.cohort, session_row.phase
    month, year, session_date = session_period(session_row)

    cycle = _existing_cycle(db, cohort, phase, month, year)

    if cycle is not None and cycle.snapshot_status == "none":
        raise SessionNotReadyError(
            f"Cohort {cohort} Phase {phase} {month} {year} was processed before "
            f"roster snapshots existed, so its report can't be rebuilt with this "
            f"session in it."
        )

    records = [
        record for row in raw_rows for record in TeamsParser.records(row.raw_response)
    ]

    sorted_records = sort_records(
        records,
        tenant_id=os.environ.get("GRAPH_TENANT_ID", ""),
        trainer_emails={trainer.email.strip().lower() for trainer in session_row.trainers},
    )

    # A guest already approved for this session comes back in under
    # the approved participant's email - session-only, nothing saved
    # beyond this session's own queue row.
    approved = _approved_guest_emails(
        db, cohort, phase, month, year, technology.id, session_date
    )

    attendance = list(sorted_records["attendance"])
    credited_guests = 0

    for guest in sorted_records["guests"]:
        email = approved.get(guest["identity_id"])
        if email:
            credited_guests += 1
            attendance += [{**record, "email": email} for record in guest["records"]]

    attendance_df, dedup_stats = DuplicateHandler.aggregate(TeamsParser.frame(attendance))

    output_filename = LearningReport.build_output_filename(
        SimpleNamespace(cohort=cohort, phase=phase, month=month, year=year)
    )
    output_path = pipeline.OUTPUT_DIR / output_filename

    label = session_row.subject or session_row.webinar_title or f"session {session_id}"

    batch_run = write_path.start_batch_run(db, folder_path_for(session_id))
    batch_run_file = write_path.create_batch_run_file(
        db, batch_run, f"Teams: {label}"[:500], "teams"
    )

    run_stats: dict = {}

    try:

        # Scratch copy with the real filename (the cycle's
        # output_filename is set from it); the real report is rebuilt
        # from the database below.
        with tempfile.TemporaryDirectory() as scratch:

            succeeded = pipeline.run_reconciliation_and_report(
                attendance_df=attendance_df,
                technology=technology.name,
                output_path=Path(scratch) / output_filename,
                cycle_info={
                    "cohort": cohort,
                    "phase": phase,
                    "month": month,
                    "year": year,
                    "session_date": session_date,
                    "note": f"Teams session {session_id}",
                },
                batch_run_file=batch_run_file,
                db_session=db,
                excluded_attendees=sorted_records["excluded"],
                guests=[
                    {key: guest[key] for key in ("identity_id", "name", "minutes")}
                    for guest in sorted_records["guests"]
                ],
                run_stats=run_stats,
            )

        if not succeeded:
            raise RuntimeError(
                "No active participants in the database to match against."
            )

    except Exception as exc:

        write_path.finish_batch_run_file(db, batch_run_file, status="failed", detail=str(exc)[:1000])
        write_path.finish_batch_run(db, batch_run, status="completed_with_errors")

        if isinstance(exc, SnapshotInvalidatedError):
            raise SessionNotReadyError(str(exc)) from exc

        raise

    left_out = run_stats.get("left_out", {})
    staff_left_out = left_out.get(STAFF_REASON, 0) + sorted_records["guests_staff"]
    trainers_left_out = left_out.get(TRAINER_REASON, 0)

    warning = None

    db.expire_all()

    try:
        regenerate_cycle(
            db,
            run_stats["reporting_cycle_id"],
            ensure_slim_template(
                pipeline.MASTER_DIR / "Company_Layout_Template.xlsx",
                pipeline.MASTER_DIR / "Company_Layout_Template.slim.xlsx",
            ),
            output_path,
        )
    except Exception as exc:
        warning = (
            f"The attendance was saved, but rebuilding the report failed ({exc}). "
            f"The previous report is unchanged - use Regenerate on the Reports "
            f"page to try again."
        )

    summary = {
        "session_id": session_id,
        "reporting_cycle_id": run_stats["reporting_cycle_id"],
        "report_filename": output_filename,
        "batch_run_id": batch_run.id,
        "session_date": session_date,
        "reports_used": len(raw_rows),
        "attendance_records": len(records),
        "attendees_with_email": int(dedup_stats["unique_participants"]),
        "registered_participants": run_stats["registered_participants"],
        "matched_participants": run_stats["matched_participants"],
        "staff_left_out": staff_left_out,
        "trainers_left_out": trainers_left_out,
        "queued_for_review": run_stats["queued_for_review"],
        "guests_queued": run_stats["guests_queued"] - credited_guests,
        "guests_credited": credited_guests,
        "guests_zero_minutes": sorted_records["guests_zero_minutes"],
        "guests_without_identity": sorted_records["guests_unidentifiable"],
        "warning": warning,
    }

    detail = (
        f"Teams session {session_id}: {summary['matched_participants']} matched, "
        f"{summary['queued_for_review']} to review, {summary['guests_queued']} "
        f"guest(s) with no email queued, {staff_left_out} staff and "
        f"{trainers_left_out} trainer(s) left out, "
        f"{summary['guests_zero_minutes']} zero-minute guest(s) counted only."
    )

    if warning:
        detail += " " + warning

    batch_run_file = db.get(type(batch_run_file), batch_run_file.id)
    batch_run_file.detail = detail[:1000]
    db.commit()

    write_path.finish_batch_run(
        db, db.get(type(batch_run), batch_run.id),
        status="completed_with_errors" if warning else "completed",
    )

    return summary


def last_applied(db: Session, session_ids: list[int]) -> dict:
    """{session_id: when its attendance was last added successfully}."""

    from lr.db.models import BatchRun, BatchRunFile

    if not session_ids:
        return {}

    folder_paths = {folder_path_for(session_id): session_id for session_id in session_ids}

    latest: dict[int, datetime] = {}

    for folder_path, processed_at in db.execute(
        select(BatchRun.folder_path, BatchRunFile.processed_at)
        .join(BatchRunFile, BatchRunFile.batch_run_id == BatchRun.id)
        .where(
            BatchRun.folder_path.in_(folder_paths),
            BatchRunFile.status == "success",
        )
    ):
        session_id = folder_paths[folder_path]
        if session_id not in latest or processed_at > latest[session_id]:
            latest[session_id] = processed_at

    return latest
