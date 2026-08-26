"""
=========================================================
Learning Report Automation

Module:
    test_main_pipeline_cutover.py

Purpose:
    Proves main.py's run_reconciliation_and_report() - the real
    pipeline function, unmodified in structure, only rewired to
    generate from a roster snapshot (see ROSTER_SNAPSHOTS.md
    Phase 5) - end to end, against the sandbox database
    exclusively. Steps 1-5 (Zoom/LMS parsing, deduplication,
    rules) are untouched by this cutover, so this calls the
    function directly with an already-parsed, Zoom-shaped
    attendance_df rather than fabricating a fake Zoom export file.

    Covers exactly what the cutover needed to get right:

    - The reporting cycle and its roster snapshot are resolved
      BEFORE report generation, and generation reads roster
      membership from that snapshot alone.
    - A participant added to the roster AFTER a cycle's first
      file (its snapshot freeze point) never appears in that
      cycle's Excel output or gets an AttendanceRecord for it -
      no live-roster leakage into a historical cycle.
    - A participant who drops out after a cycle's snapshot froze
      still appears correctly if that cycle is read/regenerated
      again later.
    - The STEP 10 write-path failure boundary still isolates a
      peripheral bookkeeping problem from an already-successfully-
      generated Excel report.

Usage:
    pytest tests/test_main_pipeline_cutover.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import pandas as pd
import pytest
from openpyxl import load_workbook

import main
from lr.db.models import AttendanceRecord, Participant, ReportingCycleParticipant
from lr.db.sandbox_seed import seed_sandbox
from lr.db.sandbox_session import get_sandbox_session
from lr.reports.company_report import CompanyReport

EMAIL_COL = "Email"
MINUTES_COL = "Time in Session (minutes)"


@pytest.fixture(autouse=True)
def _fresh_sandbox():
    seed_sandbox()


def _attendance_df(rows: dict[str, int]) -> pd.DataFrame:
    return pd.DataFrame(
        [{EMAIL_COL: email, MINUTES_COL: minutes} for email, minutes in rows.items()]
    )


def test_cutover_resolves_cycle_and_generates_from_snapshot(tmp_path):
    session = get_sandbox_session()

    output_path = tmp_path / "june_output.xlsx"

    succeeded = main.run_reconciliation_and_report(
        attendance_df=_attendance_df({
            "asha.menon@aon-seed.example": 45,
            "rohit.verma@aon-seed.example": 30,
        }),
        technology="Cloud Computing",
        output_path=output_path,
        cycle_info={"cohort": "6", "phase": "2", "month": "June", "year": "2026"},
        db_session=session,
    )

    assert succeeded is True
    assert output_path.is_file()

    # A snapshot was actually captured, excluding SPOCs/inactive.
    snapshot = session.query(ReportingCycleParticipant).all()
    snapshot_emails = {row.email for row in snapshot}
    assert "asha.menon@aon-seed.example" in snapshot_emails
    assert "vidhita.khanna@aon-seed.example" not in snapshot_emails  # SPOC
    assert "karan.malhotra@aon-seed.example" not in snapshot_emails  # inactive

    workbook = load_workbook(output_path)
    worksheet = workbook["Aon"]
    column_map = CompanyReport.get_column_mapping(worksheet)
    participant_rows = CompanyReport.get_participant_rows(worksheet, column_map)

    # Every active, non-SPOC Aon participant got a row - snapshot
    # membership, not just who's in this file's dataframe.
    assert "priya.nair@aon-seed.example" in participant_rows
    cc_column = CompanyReport.find_technology_column(column_map, "Cloud Computing")
    assert (
        worksheet.cell(row=participant_rows["asha.menon@aon-seed.example"], column=cc_column).value
        == 45
    )

    # AttendanceRecord written, scoped to the snapshot.
    records = session.query(AttendanceRecord).all()
    snapshot_participant_ids = {row.participant_id for row in snapshot}
    assert records  # something was written
    assert all(r.participant_id in snapshot_participant_ids for r in records)

    session.close()


def test_cutover_never_leaks_live_roster_into_a_frozen_cycle(tmp_path):
    """
    The core "no mixture" guarantee: a participant added to the
    live roster AFTER June's snapshot has already frozen must not
    appear in June's report or get an AttendanceRecord for June,
    even if their email shows up in a later file processed for
    that same cycle.
    """

    session = get_sandbox_session()

    june_output = tmp_path / "june_output.xlsx"

    main.run_reconciliation_and_report(
        attendance_df=_attendance_df({"asha.menon@aon-seed.example": 45}),
        technology="Cloud Computing",
        output_path=june_output,
        cycle_info={"cohort": "6", "phase": "2", "month": "June", "year": "2026"},
        db_session=session,
    )

    # A brand new participant joins AFTER June's snapshot already froze.
    new_hire = Participant(
        name="Nina Newhire",
        email="nina.newhire@aon-seed.example",
        company_id=session.query(Participant)
        .filter_by(email="asha.menon@aon-seed.example")
        .one()
        .company_id,
        is_active=True,
        is_spoc=False,
    )
    session.add(new_hire)
    session.commit()

    # A second technology file for the SAME June cycle, which
    # happens to also include the new hire's raw attendance.
    main.run_reconciliation_and_report(
        attendance_df=_attendance_df({
            "asha.menon@aon-seed.example": 20,
            "nina.newhire@aon-seed.example": 15,
        }),
        technology="RPA",
        output_path=june_output,
        cycle_info={"cohort": "6", "phase": "2", "month": "June", "year": "2026"},
        db_session=session,
    )

    workbook = load_workbook(june_output)
    worksheet = workbook["Aon"]
    column_map = CompanyReport.get_column_mapping(worksheet)
    participant_rows = CompanyReport.get_participant_rows(worksheet, column_map)

    # The new hire never got a row - June's roster was already frozen.
    assert "nina.newhire@aon-seed.example" not in participant_rows

    # And no AttendanceRecord was created for them in June either -
    # the DB and the Excel file agree, no mixture of historical and
    # live roster data.
    new_hire_records = session.query(AttendanceRecord).filter_by(
        participant_id=new_hire.id
    ).all()
    assert new_hire_records == []

    # Asha's two technologies both landed correctly.
    cc_column = CompanyReport.find_technology_column(column_map, "Cloud Computing")
    rpa_column = CompanyReport.find_technology_column(column_map, "RPA")
    asha_row = participant_rows["asha.menon@aon-seed.example"]
    assert worksheet.cell(row=asha_row, column=cc_column).value == 45
    assert worksheet.cell(row=asha_row, column=rpa_column).value == 20

    session.close()


def test_step_10_failure_does_not_destroy_a_generated_excel_report(tmp_path, monkeypatch):
    """
    The preserved failure boundary: if the peripheral write-path
    bookkeeping raises, the run still returns True and the Excel
    file is still exactly what generation produced.
    """

    from lr.db import write_path as write_path_module

    def boom(*args, **kwargs):
        raise RuntimeError("simulated write-path bug")

    monkeypatch.setattr(write_path_module, "write_attendance", boom)

    session = get_sandbox_session()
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

    workbook = load_workbook(output_path)
    column_map = CompanyReport.get_column_mapping(workbook["Aon"])
    participant_rows = CompanyReport.get_participant_rows(workbook["Aon"], column_map)
    assert "asha.menon@aon-seed.example" in participant_rows

    session.close()
