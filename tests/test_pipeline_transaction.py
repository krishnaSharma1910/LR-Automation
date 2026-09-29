"""
=========================================================
Learning Report Automation

Module:
    test_pipeline_transaction.py

Purpose:
    F3 in REVIEW_2026-09.md: a pipeline run
    (main.run_reconciliation_and_report) is all or nothing.

    For every stage that writes to the database or the report
    file, a failure is injected AFTER that stage has done its real
    work (so everything before it, and the stage itself, has
    genuinely written), and the test asserts:

    - the exception reaches the caller (nothing is swallowed)
    - every table in the database is exactly as it was before the
      run - every row, every column
    - the report file is exactly as it was: byte-identical if it
      existed, absent if the run would have created it

    Both situations a run can start from are covered: a brand-new
    cycle (the run creates the cycle and captures its snapshot)
    and a cycle whose report already exists from an earlier
    technology.

    Also: the batch-history record of a failed file is complete
    (status "failed", no reference to anything rolled back), a
    skipped run leaves nothing behind, and the promote-mappings
    bug the old catch-all was hiding stays fixed.

    Runs against the sandbox database (lr/db/sandbox_seed.py),
    with synthetic participants only - same fixture as
    tests/test_main_pipeline_cutover.py.

Usage:
    pytest tests/test_pipeline_transaction.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import hashlib

import pandas as pd
import pytest
from sqlalchemy import select

import main
from lr.db import models, write_path
from lr.db import roster_snapshot
from lr.db.sandbox_seed import seed_sandbox
from lr.db.sandbox_session import get_sandbox_session
from lr.exporters import snapshot_report

CYCLE = {"cohort": "6", "phase": "2", "month": "June", "year": "2026"}

# A registered attendee, a username-match alias (drives a promoted
# mapping), an unknown attendee (drives an unmatched row) and a
# SPOC - so every write step has something real to write.
FIRST_FILE = {
    "asha.menon@aon-seed.example": 45,
    "rohit.verma@aon-seed.example": 30,
    "priya.nair@othermail.example": 25,
    "nobody.known@elsewhere.example": 12,
    "vidhita.khanna@aon-seed.example": 50,
}
SECOND_FILE = {
    "asha.menon@aon-seed.example": 60,
    "meera.iyer@typo-mail.example": 40,
    "someone.else@elsewhere.example": 9,
}


class InjectedFailure(RuntimeError):
    pass


@pytest.fixture(autouse=True)
def _fresh_sandbox():
    seed_sandbox()


def _attendance(rows: dict) -> pd.DataFrame:
    return pd.DataFrame(
        [{"Email": email, "Time in Session (minutes)": minutes} for email, minutes in rows.items()]
    )


def _database_state() -> dict:
    """Every row of every table, every column - read through a fresh
    session so nothing cached can hide a change."""

    session = get_sandbox_session()
    try:
        state = {}
        for name, table in sorted(models.Base.metadata.tables.items()):
            rows = session.execute(select(table)).all()
            state[name] = sorted(repr(tuple(row)) for row in rows)
        return state
    finally:
        session.close()


def _file_state(path):
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run(output_path, rows, batch_run_file=None, session=None):
    """Always hands the pipeline a sandbox session: with none, it
    runs against the default DATABASE_URL instead, and these tests
    would be measuring a database the run never touched."""

    own_session = session is None
    if own_session:
        session = get_sandbox_session()

    try:
        return main.run_reconciliation_and_report(
            attendance_df=_attendance(rows),
            technology="RPA" if rows is SECOND_FILE else "Cloud Computing",
            output_path=output_path,
            cycle_info=CYCLE,
            batch_run_file=batch_run_file,
            db_session=session,
        )
    finally:
        if own_session:
            session.close()


def _fail_after(monkeypatch, owner, name):
    """Replace owner.name with a version that does its real work and
    then raises - so the failure lands after the stage wrote."""

    real = getattr(owner, name)

    def run_then_fail(*args, **kwargs):
        real(*args, **kwargs)
        raise InjectedFailure(f"injected after {name}")

    monkeypatch.setattr(owner, name, run_then_fail)


# (label, module holding the function, function name) - every step
# of a run that writes, in the order a run reaches them.
STAGES = [
    ("reporting cycle created", write_path, "get_or_create_reporting_cycle"),
    ("roster snapshot captured", roster_snapshot, "capture_snapshot"),
    ("report file generated", snapshot_report, "generate_from_snapshot"),
    ("report filename recorded", write_path, "set_reporting_cycle_output_filename"),
    ("attendance written", write_path, "write_attendance"),
    ("mappings promoted", write_path, "promote_reconciliation_suggestions"),
    ("unmatched attendees written", write_path, "write_unmatched_attendees"),
    ("batch file marked success", write_path, "finish_batch_run_file"),
]


# Every stage from both starting points - except capturing the
# snapshot on an existing cycle, which a run never does (a snapshot
# is only captured when the run itself created the cycle).
CASES = [
    pytest.param(starting_point, label, owner, name, id=f"{label} / {starting_point}")
    for starting_point in ("new cycle", "existing report")
    for label, owner, name in STAGES
    if not (starting_point == "existing report" and name == "capture_snapshot")
]


@pytest.mark.parametrize("starting_point,label,owner,name", CASES)
def test_a_failure_at_any_stage_leaves_database_and_report_untouched(
    tmp_path, monkeypatch, starting_point, label, owner, name
):

    output_path = tmp_path / "report.xlsx"

    if starting_point == "existing report":
        # An earlier technology for the same cycle already succeeded:
        # the cycle, its snapshot, its attendance and the report file
        # all exist, and must all survive the failed run unchanged.
        assert _run(output_path, FIRST_FILE) is True
        rows = SECOND_FILE
    else:
        rows = FIRST_FILE

    history = get_sandbox_session()
    batch_run = write_path.start_batch_run(history, "pytest-transaction")
    batch_run_file = write_path.create_batch_run_file(history, batch_run, "file.csv", "zoom")

    database_before = _database_state()
    file_before = _file_state(output_path)

    _fail_after(monkeypatch, owner, name)

    with pytest.raises(InjectedFailure):
        _run(output_path, rows, batch_run_file=batch_run_file, session=history)

    history.close()

    assert _database_state() == database_before, f"partial writes after failure at: {label}"
    assert _file_state(output_path) == file_before, f"report file changed after failure at: {label}"


def test_a_skipped_run_leaves_nothing_behind(tmp_path, monkeypatch):
    """The run's other non-success outcome: no active participants,
    so it returns False - after the cycle and its snapshot were
    already created. Those must not survive either."""

    monkeypatch.setattr(
        main, "load_participants",
        lambda session: (pd.DataFrame(), {"total_records": 0}),
    )

    database_before = _database_state()
    output_path = tmp_path / "report.xlsx"

    assert _run(output_path, FIRST_FILE) is False

    assert _database_state() == database_before
    assert not output_path.exists()


def test_a_failed_file_leaves_complete_batch_history_and_no_partial_data(tmp_path, monkeypatch):
    """
    Through run_batch(), the way the API and CLI run files: the
    failed file's data is rolled back, and batch history records
    the failure completely - the BatchRun is finished, the file is
    "failed" with the error, and it points at no reporting cycle or
    technology (the ones the run created were rolled back). Nothing
    is left "running".
    """

    folder = tmp_path / "batch"
    folder.mkdir()
    (folder / "zoom-export.csv").write_text("synthetic,placeholder\n")

    monkeypatch.setattr(main, "detect_report_type", lambda path: "zoom")
    monkeypatch.setattr(main, "get_session", get_sandbox_session)
    monkeypatch.setattr(main, "write_batch_log", lambda folder, results: None)

    def process(zoom_file, batch_run_file=None, db_session=None):
        _run(tmp_path / "report.xlsx", FIRST_FILE, batch_run_file=batch_run_file, session=db_session)
        return True, tmp_path / "report.xlsx"

    monkeypatch.setattr(main, "process_zoom_report", process)
    _fail_after(monkeypatch, write_path, "write_unmatched_attendees")

    database_before = _database_state()

    results = main.run_batch(folder)

    assert [r["status"] for r in results] == ["failed"]
    assert "injected after write_unmatched_attendees" in results[0]["detail"]

    after = _database_state()
    changed = {name for name in after if after[name] != database_before[name]}
    assert changed == {"batch_runs", "batch_run_files"}

    session = get_sandbox_session()
    try:
        batch_run = session.execute(select(models.BatchRun)).scalar_one()
        batch_file = session.execute(select(models.BatchRunFile)).scalar_one()
    finally:
        session.close()

    assert batch_run.status == "completed_with_errors"
    assert batch_run.completed_at is not None
    assert batch_file.status == "failed"
    assert "injected" in batch_file.detail
    assert batch_file.reporting_cycle_id is None
    assert batch_file.technology_id is None
    assert not (tmp_path / "report.xlsx").exists()


def test_a_successful_run_commits_everything_and_updates_the_callers_batch_file(tmp_path):

    history = get_sandbox_session()
    batch_run = write_path.start_batch_run(history, "pytest-transaction")
    batch_run_file = write_path.create_batch_run_file(history, batch_run, "file.csv", "zoom")

    assert _run(tmp_path / "report.xlsx", FIRST_FILE, batch_run_file=batch_run_file, session=history) is True

    # The caller's own object reflects the committed outcome (run_batch
    # and main() read it to decide whether to record "skipped").
    assert batch_run_file.status == "success"
    assert batch_run_file.reporting_cycle_id is not None
    history.close()

    session = get_sandbox_session()
    try:
        assert session.query(models.AttendanceRecord).count() > 0
        assert session.query(models.UnmatchedAttendee).count() > 0
        assert session.query(models.ReconciliationMapping).count() > 0
        assert session.query(models.ReportingCycleParticipant).count() > 0
    finally:
        session.close()


def test_username_match_suggestions_are_promoted_to_mappings():
    """
    The bug the old catch-all hid from 2026-09-21: dict() over a
    SQLAlchemy Result raised "'ChunkedIteratorResult' object is not
    subscriptable", so no suggestion was ever promoted - and, since
    it failed mid write-path, nothing after it was written either.
    """

    session = get_sandbox_session()
    try:
        suggestions = pd.DataFrame([{
            "zoom_email": "Priya.Nair@OtherMail.example",
            "registered_email": "priya.nair@aon-seed.example",
            "reason": "Username match",
            "confidence": 95,
        }])

        promoted = write_path.promote_reconciliation_suggestions(
            session, suggestions, approved_by="pytest"
        )

        assert promoted == 1
        mapping = session.execute(select(models.ReconciliationMapping)).scalar_one()
        assert mapping.source_email == "priya.nair@othermail.example"
        participant = session.get(models.Participant, mapping.registered_participant_id)
        assert participant.email == "priya.nair@aon-seed.example"
    finally:
        session.close()
