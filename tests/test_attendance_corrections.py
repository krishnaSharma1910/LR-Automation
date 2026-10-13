"""
=========================================================
Learning Report Automation

Module:
    test_attendance_corrections.py

Purpose:
    lr/db/attendance_corrections.py against the sandbox only:
    corrections are all-or-nothing, never above the cap, logged
    with the value they replaced, idempotent, and not undone when
    the same file is processed again.

Usage:
    pytest tests/test_attendance_corrections.py -v

Author:
    Krishna Sharma
=========================================================
"""

import pandas as pd
import pytest
from openpyxl import Workbook

from lr.db import write_path
from lr.db.attendance_corrections import (
    Correction,
    CorrectionError,
    apply_corrections,
    load_corrections,
)
from lr.db.models import AttendanceCorrection, AttendanceRecord, Participant, Technology
from lr.db.sandbox_seed import seed_sandbox
from lr.db.sandbox_session import get_sandbox_session

ASHA = "asha.menon@aon-seed.example"
ROHIT = "rohit.verma@aon-seed.example"


@pytest.fixture(autouse=True)
def _fresh_sandbox():
    seed_sandbox()


@pytest.fixture
def session():
    session = get_sandbox_session()
    yield session
    session.close()


@pytest.fixture
def june(session):
    cycle, _ = write_path.get_or_create_reporting_cycle(
        session, cohort="6", phase="2", month="June", year="2026"
    )
    session.commit()
    return cycle


def _ids(session, email, technology):
    return (
        session.query(Participant).filter_by(email=email).one().id,
        session.query(Technology).filter_by(name=technology).one().id,
    )


def _record(session, cycle, email, technology, minutes, status="Present"):
    participant_id, technology_id = _ids(session, email, technology)
    session.add(AttendanceRecord(
        participant_id=participant_id, technology_id=technology_id,
        reporting_cycle_id=cycle.id, raw_minutes=minutes,
        raw_minutes_is_exact=False, status=status,
    ))
    session.commit()


def _get(session, cycle, email, technology):
    participant_id, technology_id = _ids(session, email, technology)
    return session.query(AttendanceRecord).filter_by(
        participant_id=participant_id, technology_id=technology_id,
        reporting_cycle_id=cycle.id,
    ).one_or_none()


def _fix(email, technology, minutes, reason="team fix", month="June"):
    return Correction("6", "2", month, "2026", email, technology, minutes, reason)


def test_review_resolved_and_minutes_moved_are_logged(session, june):

    _record(session, june, ASHA, "AI", 0, status="Review")
    _record(session, june, ROHIT, "PLS", 68)

    results = apply_corrections(
        session,
        [_fix(ASHA, "AI", 61), _fix(ROHIT, "PLS", 0), _fix(ASHA, "PLS", 68)],
        corrected_by="Krishna", source="fixes.xlsx", dry_run=False,
    )

    assert [r["outcome"] for r in results] == ["changed", "changed", "created"]

    asha_ai = _get(session, june, ASHA, "AI")
    assert (asha_ai.raw_minutes, asha_ai.status) == (61, "Present")
    rohit_pls = _get(session, june, ROHIT, "PLS")
    assert (rohit_pls.raw_minutes, rohit_pls.status) == (0, "Absent")
    assert _get(session, june, ASHA, "PLS").raw_minutes == 68

    log = {c.attendance_record_id: c for c in session.query(AttendanceCorrection)}
    assert len(log) == 3
    entry = log[asha_ai.id]
    assert (entry.old_raw_minutes, entry.old_status) == (0, "Review")
    assert (entry.new_raw_minutes, entry.new_status) == (61, "Present")
    assert (entry.corrected_by, entry.source, entry.reason) == ("Krishna", "fixes.xlsx", "team fix")
    assert log[_get(session, june, ASHA, "PLS").id].old_raw_minutes is None


def test_dry_run_writes_nothing(session, june):

    _record(session, june, ASHA, "AI", 0, status="Review")

    results = apply_corrections(session, [_fix(ASHA, "AI", 61)], corrected_by="Krishna")

    assert results[0]["outcome"] == "changed"
    assert _get(session, june, ASHA, "AI").status == "Review"
    assert session.query(AttendanceCorrection).count() == 0


def test_reapplying_changes_nothing(session, june):

    _record(session, june, ASHA, "AI", 10)
    apply_corrections(session, [_fix(ASHA, "AI", 61)], corrected_by="K", dry_run=False)

    results = apply_corrections(session, [_fix(ASHA, "AI", 61)], corrected_by="K", dry_run=False)

    assert results[0]["outcome"] == "unchanged"
    assert session.query(AttendanceCorrection).count() == 1


@pytest.mark.parametrize(
    "bad, message",
    [
        (_fix(ASHA, "Cloud Computing", 101), "above the Cloud Computing cap of 100"),
        (_fix("nobody@example.com", "AI", 10), "no participant"),
        (_fix(ASHA, "Basket Weaving", 10), "unknown subject"),
        (_fix(ASHA, "AI", 10, month="March"), "no reporting cycle"),
        (_fix(ASHA, "AI", 10, reason=""), "a reason is required"),
    ],
)
def test_any_bad_row_stops_every_row(session, june, bad, message):

    _record(session, june, ROHIT, "AI", 10)

    with pytest.raises(CorrectionError, match=message):
        apply_corrections(
            session, [_fix(ROHIT, "AI", 50), bad], corrected_by="K", dry_run=False
        )

    assert _get(session, june, ROHIT, "AI").raw_minutes == 10
    assert session.query(AttendanceCorrection).count() == 0


def test_same_cell_twice_is_refused(session, june):

    with pytest.raises(CorrectionError, match="listed more than once"):
        apply_corrections(
            session, [_fix(ASHA, "AI", 10), _fix(ASHA, "AI", 20)], corrected_by="K"
        )


def test_reprocessing_the_file_keeps_the_correction(session, june):

    _record(session, june, ASHA, "AI", 0, status="Review")
    _record(session, june, ROHIT, "AI", 30)
    apply_corrections(session, [_fix(ASHA, "AI", 61)], corrected_by="K", dry_run=False)

    participant_df = pd.DataFrame([
        {"email": email, "participant_id": _ids(session, email, "AI")[0]}
        for email in (ASHA, ROHIT)
    ])
    empty = pd.DataFrame(columns=["email"])

    write_path.write_attendance(
        session,
        participant_df=participant_df,
        final_attendance_df=pd.DataFrame(
            [{"email": ROHIT, "attendance_minutes": 45}],
        ),
        review_candidates_df=pd.DataFrame(columns=["zoom_email", "registered_email"]),
        ignored_df=empty,
        suggestions_df=pd.DataFrame(columns=["registered_email"]),
        technology_name="AI",
        technology_lookup=write_path.build_technology_lookup(session),
        reporting_cycle=june,
        batch_run_file=None,
    )

    session.expire_all()
    assert _get(session, june, ASHA, "AI").raw_minutes == 61
    assert _get(session, june, ROHIT, "AI").raw_minutes == 45


def test_load_corrections_reads_only_rows_marked_yes(tmp_path):

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Apply?", "Cohort", "Phase", "Month", "Year", "Email", "Subject", "Minutes to apply", "Reason"])
    sheet.append(["Yes", "6", "2", "June", "2026", " Asha.Menon@Aon-Seed.example ", "AI", 61, "fix"])
    sheet.append(["No", "6", "2", "June", "2026", ROHIT, "AI", 5, "skip me"])
    path = tmp_path / "fixes.xlsx"
    workbook.save(path)

    assert load_corrections(path) == [
        Correction("6", "2", "June", "2026", ASHA, "AI", 61, "fix")
    ]


def test_load_corrections_rejects_a_non_whole_number(tmp_path):

    path = tmp_path / "fixes.csv"
    path.write_text(
        "Cohort,Phase,Month,Year,Email,Subject,Minutes to apply,Reason\n"
        f"6,2,June,2026,{ASHA},AI,12.5,fix\n"
    )

    with pytest.raises(CorrectionError, match="whole number"):
        load_corrections(path)
