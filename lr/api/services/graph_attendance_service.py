"""
=========================================================
Learning Report Automation

Module:
    graph_attendance_service.py

Purpose:
    Fetches Microsoft Graph attendance reports for a
    scheduled_sessions row, stores the raw response (so matching can
    be re-run without re-fetching), and runs the existing
    reconciliation ladder against it unchanged
    (ARCHITECTURE_CONTRACT.md clause 13):

        TeamsParser -> DuplicateHandler -> AttendanceMapper
        -> classify_unmatched_attendees -> EmailReconciliation
        -> NameReconciliation

    Deliberately does NOT write AttendanceRecord/UnmatchedAttendee
    rows or touch reporting_cycle/Excel generation - scheduled_sessions
    has no reporting_cycle/technology tie yet, and wiring that up is
    separate, larger work. This stops at "what would reconciliation
    find," the same boundary the written spec drew.

    Cannot be exercised live yet: Graph attendance calls need
    OnlineMeetingArtifact.Read.All (admin consent) and a per-organiser
    Teams application access policy, neither granted
    (see the IT follow-up in ARCHITECTURE_CONTRACT.md). Built and
    tested against a mocked Graph API so the build starts, not waits,
    once permissions land.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import os

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from lr.db.models import GraphAttendanceRaw, ScheduledSession
from lr.db.repository import load_participants
from lr.graph.client import get_attendance_report, list_attendance_reports
from lr.mappers.attendance_mapper import AttendanceMapper
from lr.parsers.teams_parser import TeamsParser
from lr.processors.duplicate_handler import DuplicateHandler
from lr.reconciliation.email_reconciliation import EmailReconciliation
from lr.reconciliation.name_reconciliation import NameReconciliation
from lr.rules.attendance_rules import classify_unmatched_attendees

# Same env var graph_meeting_service.py reads (GRAPH_ORGANISER_UPN) -
# duplicated as a plain local check rather than importing that
# module's private helper across service modules.
ORGANISER_UPN_ENV = "GRAPH_ORGANISER_UPN"


class SessionNotFoundError(Exception):
    pass


class NoOnlineMeetingError(Exception):
    """The session has no graph_online_meeting_id yet - either no
    meeting has been created for it (POST /sessions/{id}/meeting first),
    or Graph hadn't resolved the id at creation time (see
    lr/graph/client.py's propagation-delay note)."""
    pass


class NoAttendanceDataError(Exception):
    """No attendance has been fetched for this session yet - call
    fetch_and_store_attendance() first."""
    pass


class GraphAttendanceFetchError(Exception):
    """Wraps a lr.graph failure (GraphNotConfiguredError, GraphAuthError,
    GraphRequestError) with the session id. Expected until IT grants
    OnlineMeetingArtifact.Read.All and the per-organiser Teams
    application access policy - a 403/401 here is that, not a bug."""
    pass


def _session(db: Session, session_id: int) -> ScheduledSession:
    session_row = db.get(ScheduledSession, session_id)
    if session_row is None:
        raise SessionNotFoundError(f"No session with id {session_id}")
    return session_row


def fetch_and_store_attendance(
    db: Session, session_id: int
) -> list[GraphAttendanceRaw]:
    """Fetches every attendance report currently available for the
    session's Graph meeting and stores each as a new row - always an
    insert, never an upsert: a report fetched twice is two rows of
    history, not one overwritten value (see GraphAttendanceRaw's
    docstring)."""

    session_row = _session(db, session_id)

    if not session_row.graph_online_meeting_id:
        raise NoOnlineMeetingError(
            f"Session {session_id} has no graph_online_meeting_id - "
            "create the meeting first (POST /sessions/{id}/meeting)"
        )

    try:
        organiser_upn = os.environ.get(ORGANISER_UPN_ENV, "").strip()
        if not organiser_upn:
            raise GraphAttendanceFetchError(
                f"{ORGANISER_UPN_ENV} is not set (see .env.example)"
            )
        reports = list_attendance_reports(
            organiser_upn, session_row.graph_online_meeting_id
        )
        stored = []
        for summary in reports:
            report_id = summary["id"]
            raw_response = get_attendance_report(
                organiser_upn, session_row.graph_online_meeting_id, report_id
            )
            row = GraphAttendanceRaw(
                scheduled_session_id=session_row.id,
                graph_online_meeting_id=session_row.graph_online_meeting_id,
                graph_report_id=report_id,
                raw_response=raw_response,
            )
            db.add(row)
            stored.append(row)
    except GraphAttendanceFetchError:
        raise
    except Exception as exc:
        raise GraphAttendanceFetchError(
            f"Graph attendance fetch failed for session {session_id}: {exc}"
        ) from exc

    db.commit()
    for row in stored:
        db.refresh(row)

    return stored


def _latest_raw_rows_per_report(db: Session, session_id: int) -> list[GraphAttendanceRaw]:
    """One row per graph_report_id: the most recently fetched copy of
    each report, in case a report was fetched more than once."""

    rows = db.execute(
        select(GraphAttendanceRaw)
        .where(GraphAttendanceRaw.scheduled_session_id == session_id)
        .order_by(GraphAttendanceRaw.fetched_at.desc())
    ).scalars().all()

    latest_by_report: dict[str, GraphAttendanceRaw] = {}
    for row in rows:
        latest_by_report.setdefault(row.graph_report_id, row)

    return list(latest_by_report.values())


def reconcile_attendance(db: Session, session_id: int) -> dict:
    """Runs the stored, already-fetched attendance through the same
    ladder Zoom attendance goes through, and returns a summary of what
    it found. Never re-fetches from Graph - see
    _latest_raw_rows_per_report()."""

    _session(db, session_id)

    raw_rows = _latest_raw_rows_per_report(db, session_id)
    if not raw_rows:
        raise NoAttendanceDataError(
            f"No attendance fetched yet for session {session_id} - "
            "call POST /sessions/{id}/attendance/fetch first"
        )

    parsed_frames = [TeamsParser.load(row.raw_response) for row in raw_rows]
    attendance_df = pd.concat(parsed_frames, ignore_index=True)

    deduped_df, dedup_stats = DuplicateHandler.aggregate(attendance_df)

    participant_df, _ = load_participants(db)

    mapped_df, unmatched_df, mapping_stats = AttendanceMapper.map(
        participant_df, deduped_df
    )
    ignored_df, review_df = classify_unmatched_attendees(unmatched_df)

    suggestions_df, unresolved_df, email_stats = EmailReconciliation.reconcile(
        review_df, participant_df
    )
    name_suggestions_df, name_unmatched_df = NameReconciliation.reconcile(
        unresolved_df, participant_df
    )

    return {
        "reports_used": [row.graph_report_id for row in raw_rows],
        "raw_records": dedup_stats["raw_records"],
        "unique_participants": dedup_stats["unique_participants"],
        "registered_participants": mapping_stats["registered_participants"],
        "matched_participants": int(mapping_stats["matched_participants"]),
        "absent_participants": int(mapping_stats["absent_participants"]),
        "unregistered_attendees": mapping_stats["unregistered_attendees"],
        "ignored_unregistered": len(ignored_df),
        "email_match_suggestions": email_stats["suggestions_found"],
        "still_unmatched_after_email": email_stats["still_unmatched"],
        "name_match_suggestions": len(name_suggestions_df),
        "still_unmatched_after_name": len(name_unmatched_df),
    }
