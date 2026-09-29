"""
=========================================================
Learning Report Automation

Module:
    test_snapshot_lifecycle.py

Purpose:
    Proves the roster-snapshot reset/replace lifecycle (see
    ROSTER_SNAPSHOTS.md and lr/db/roster_snapshot.py) - the
    admin escape hatch for a snapshot captured incorrectly.
    Uses the sandbox exclusively.

    Covers:
    - Reset (frozen -> invalidated): valid transition, rejected
      for a cycle with no snapshot, rejected as a duplicate.
    - Replacement capture (invalidated -> frozen v2): valid
      transition, rejected without a prior reset, never touches
      the invalidated version's rows.
    - Generation/regeneration refuse an invalidated cycle outright
      - no silent reuse, no silent live-roster fallback.
    - The grandfathered-cycle protection this whole feature is
      built around survives: reset is refused for a cycle that
      has never had a snapshot, and nothing here can accidentally
      give one a snapshot for the first time.
    - Full history (old + new versions, reset + capture events)
      stays queryable after a replacement.
    - The full pipeline (main.run_reconciliation_and_report) fails
      loudly and immediately for an invalidated cycle - no Excel
      written, no live-roster leak.

Usage:
    pytest tests/test_snapshot_lifecycle.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import pandas as pd
import pytest

import main
from config.settings import MASTER_DIR
from lr.db import write_path
from lr.db.models import Participant, ReportingCycle, ReportingCycleParticipant
from lr.db.roster_snapshot import (
    NoSnapshotToResetError,
    SnapshotAlreadyInvalidatedError,
    SnapshotInvalidatedError,
    SnapshotNotInvalidatedError,
    capture_replacement_snapshot,
    capture_snapshot,
    get_current_snapshot_rows,
    list_snapshot_events,
    reset_snapshot,
)
from lr.db.sandbox_seed import seed_sandbox
from lr.db.sandbox_session import get_sandbox_session
from lr.exporters import snapshot_report

EMAIL_COL = "Email"
MINUTES_COL = "Time in Session (minutes)"

REAL_TEMPLATE = MASTER_DIR / "Company_Layout_Template.xlsx"
REQUIRES_REAL_TEMPLATE = pytest.mark.skipif(
    not REAL_TEMPLATE.exists(), reason="real master template not available locally"
)


@pytest.fixture(autouse=True)
def _fresh_sandbox():
    seed_sandbox()


def _attendance_df(rows: dict[str, int]) -> pd.DataFrame:
    return pd.DataFrame(
        [{EMAIL_COL: email, MINUTES_COL: minutes} for email, minutes in rows.items()]
    )


def _frozen_cycle(session):
    cycle, _ = write_path.get_or_create_reporting_cycle(
        session, cohort="6", phase="2", month="June", year="2026"
    )
    capture_snapshot(session, cycle.id)
    return cycle


def test_reset_transitions_frozen_to_invalidated_and_records_an_event():
    session = get_sandbox_session()
    cycle = _frozen_cycle(session)

    reset_snapshot(session, cycle.id, actor="admin@example.com", reason="wrong roster")

    session.refresh(cycle)
    assert cycle.snapshot_status == "invalidated"
    assert cycle.latest_snapshot_version == 1  # pointer kept, not cleared

    events = list_snapshot_events(session, cycle.id)
    assert len(events) == 2  # captured (v1), then reset
    reset_event = next(e for e in events if e.event_type == "reset")
    assert reset_event.actor == "admin@example.com"
    assert reset_event.reason == "wrong roster"
    assert reset_event.snapshot_version == 1
    assert reset_event.participant_count > 0

    session.close()


def test_reset_never_deletes_the_invalidated_rows():
    session = get_sandbox_session()
    cycle = _frozen_cycle(session)

    before_ids = {row.id for row in get_current_snapshot_rows(session, cycle.id)}
    assert before_ids

    reset_snapshot(session, cycle.id, actor="admin@example.com", reason="wrong roster")

    # The rows are still physically present, just no longer
    # returned as "current" (get_current_snapshot_rows is empty
    # for an invalidated cycle - see next test).
    still_there = session.query(ReportingCycleParticipant).filter_by(
        reporting_cycle_id=cycle.id, snapshot_version=1
    ).all()
    assert {row.id for row in still_there} == before_ids

    session.close()


def test_invalidated_cycle_returns_no_current_snapshot():
    session = get_sandbox_session()
    cycle = _frozen_cycle(session)

    reset_snapshot(session, cycle.id, actor="admin@example.com", reason="wrong roster")

    assert get_current_snapshot_rows(session, cycle.id) == []

    session.close()


def test_reset_rejects_a_cycle_with_no_snapshot():
    """Covers both a grandfathered cycle (never had one, by design)
    and a genuinely brand-new cycle nobody has captured yet - the
    exact protection the earlier pre-merge audit fixed a real bug
    around."""

    session = get_sandbox_session()
    grandfathered, _ = write_path.get_or_create_reporting_cycle(
        session, cohort="6", phase="2", month="August", year="2026"
    )

    with pytest.raises(NoSnapshotToResetError):
        reset_snapshot(session, grandfathered.id, actor="admin@example.com", reason="x")

    # Confirmed untouched - reset must never accidentally give a
    # grandfathered cycle its first snapshot.
    session.refresh(grandfathered)
    assert grandfathered.snapshot_status == "none"
    assert grandfathered.latest_snapshot_version is None

    session.close()


def test_reset_twice_is_rejected_not_silently_duplicated():
    session = get_sandbox_session()
    cycle = _frozen_cycle(session)

    reset_snapshot(session, cycle.id, actor="admin@example.com", reason="first reason")

    with pytest.raises(SnapshotAlreadyInvalidatedError):
        reset_snapshot(session, cycle.id, actor="admin@example.com", reason="second reason")

    events = list_snapshot_events(session, cycle.id)
    reset_events = [e for e in events if e.event_type == "reset"]
    assert len(reset_events) == 1
    assert reset_events[0].reason == "first reason"

    session.close()


def test_replacement_capture_requires_a_prior_reset():
    session = get_sandbox_session()
    cycle = _frozen_cycle(session)  # frozen, never reset

    with pytest.raises(SnapshotNotInvalidatedError):
        capture_replacement_snapshot(session, cycle.id, actor="admin@example.com")

    grandfathered, _ = write_path.get_or_create_reporting_cycle(
        session, cohort="6", phase="2", month="August", year="2026"
    )
    with pytest.raises(SnapshotNotInvalidatedError):
        capture_replacement_snapshot(session, grandfathered.id, actor="admin@example.com")

    session.close()


def test_replacement_capture_creates_a_new_version_and_refreezes():
    session = get_sandbox_session()
    cycle = _frozen_cycle(session)

    reset_snapshot(session, cycle.id, actor="admin@example.com", reason="missing 3 people")

    # The correction: a participant is added to the live roster
    # AFTER reset, BEFORE replacement capture.
    aon_id = session.query(Participant).filter_by(
        email="asha.menon@aon-seed.example"
    ).one().company_id
    session.add(Participant(
        name="Newly Added", email="newly.added@aon-seed.example",
        company_id=aon_id, is_active=True, is_spoc=False,
    ))
    session.commit()

    new_rows = capture_replacement_snapshot(session, cycle.id, actor="admin@example.com")
    new_emails = {row.email for row in new_rows}
    assert "newly.added@aon-seed.example" in new_emails
    assert all(row.snapshot_version == 2 for row in new_rows)

    session.refresh(cycle)
    assert cycle.snapshot_status == "frozen"
    assert cycle.latest_snapshot_version == 2

    # get_current_snapshot_rows now returns v2, not v1.
    current = get_current_snapshot_rows(session, cycle.id)
    assert {row.id for row in current} == {row.id for row in new_rows}

    # v1's rows are UNTOUCHED - still there, still correct history.
    v1_rows = session.query(ReportingCycleParticipant).filter_by(
        reporting_cycle_id=cycle.id, snapshot_version=1
    ).all()
    assert v1_rows
    assert "newly.added@aon-seed.example" not in {r.email for r in v1_rows}

    events = list_snapshot_events(session, cycle.id)
    assert [e.event_type for e in events] == ["captured", "reset", "captured"]
    assert events[0].snapshot_version == 2  # newest first
    assert events[0].actor == "admin@example.com"

    session.close()


def test_capture_snapshot_refuses_an_invalidated_cycle():
    """The automatic pipeline path must never treat 'invalidated'
    as 'needs capturing' - only the explicit replacement action
    may transition out of this state."""

    session = get_sandbox_session()
    cycle = _frozen_cycle(session)
    reset_snapshot(session, cycle.id, actor="admin@example.com", reason="wrong")

    with pytest.raises(SnapshotInvalidatedError):
        capture_snapshot(session, cycle.id)

    session.refresh(cycle)
    assert cycle.snapshot_status == "invalidated"  # unchanged

    session.close()


@REQUIRES_REAL_TEMPLATE
def test_generate_from_snapshot_refuses_an_invalidated_cycle(tmp_path):
    session = get_sandbox_session()
    cycle = _frozen_cycle(session)
    reset_snapshot(session, cycle.id, actor="admin@example.com", reason="wrong")

    slim_path = snapshot_report.ensure_slim_template(
        REAL_TEMPLATE,
        tmp_path / "slim.xlsx",
    )
    output_path = tmp_path / "output.xlsx"

    empty = pd.DataFrame(columns=["email"])
    empty_review = pd.DataFrame(columns=["zoom_email", "candidate_email"])
    empty_corrected = pd.DataFrame(columns=["registered_email"])
    attendance_df = pd.DataFrame([
        {"email": "asha.menon@aon-seed.example", "attendance_minutes": 45, "company": "Aon"},
    ])

    with pytest.raises(SnapshotInvalidatedError):
        snapshot_report.generate_from_snapshot(
            session, cycle.id, slim_path, output_path,
            final_attendance_df=attendance_df,
            review_candidates_df=empty_review,
            ignored_df=empty,
            suggestions_df=empty_corrected,
            technology="Cloud Computing",
        )

    assert not output_path.exists()  # no Excel written at all

    session.close()


@REQUIRES_REAL_TEMPLATE
def test_regenerate_cycle_refuses_an_invalidated_cycle(tmp_path):
    session = get_sandbox_session()
    cycle = _frozen_cycle(session)
    reset_snapshot(session, cycle.id, actor="admin@example.com", reason="wrong")

    slim_path = snapshot_report.ensure_slim_template(
        REAL_TEMPLATE,
        tmp_path / "slim.xlsx",
    )

    with pytest.raises(SnapshotInvalidatedError):
        snapshot_report.regenerate_cycle(
            session, cycle.id, slim_path, tmp_path / "regen.xlsx"
        )

    session.close()


def test_full_pipeline_refuses_an_invalidated_cycle_with_no_live_roster_leak(tmp_path):
    """End-to-end: main.run_reconciliation_and_report() must raise
    immediately for an invalidated cycle, before any reconciliation
    work or Excel generation happens - not fall back to the live
    roster for a "best effort" report."""

    session = get_sandbox_session()
    cycle = _frozen_cycle(session)
    reset_snapshot(session, cycle.id, actor="admin@example.com", reason="wrong roster")

    output_path = tmp_path / "output.xlsx"

    with pytest.raises(SnapshotInvalidatedError):
        main.run_reconciliation_and_report(
            attendance_df=_attendance_df({"asha.menon@aon-seed.example": 45}),
            technology="Cloud Computing",
            output_path=output_path,
            cycle_info={"cohort": "6", "phase": "2", "month": "June", "year": "2026"},
            db_session=session,
        )

    assert not output_path.is_file()

    # Still invalidated - the failed attempt didn't mutate state.
    session.refresh(cycle)
    assert cycle.snapshot_status == "invalidated"

    session.close()


def test_full_pipeline_works_again_after_explicit_replacement(tmp_path):
    """The other half of the story: once an admin captures a
    replacement, the pipeline resumes working normally."""

    session = get_sandbox_session()
    cycle = _frozen_cycle(session)
    reset_snapshot(session, cycle.id, actor="admin@example.com", reason="wrong roster")
    capture_replacement_snapshot(session, cycle.id, actor="admin@example.com")

    output_path = tmp_path / "output.xlsx"

    succeeded = main.run_reconciliation_and_report(
        attendance_df=_attendance_df({"asha.menon@aon-seed.example": 45}),
        technology="Cloud Computing",
        output_path=output_path,
        cycle_info={"cohort": "6", "phase": "2", "month": "June", "year": "2026"},
        db_session=session,
    )

    assert succeeded is True
    assert output_path.is_file()

    session.close()
