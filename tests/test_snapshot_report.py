"""
=========================================================
Learning Report Automation

Module:
    test_snapshot_report.py

Purpose:
    Proves lr/exporters/snapshot_report.py (ROSTER_SNAPSHOTS.md
    Phases 2 and 3) against the roster-snapshot sandbox and
    throwaway workbook files only - never production. Covers:

    - slim_template() correctly strips a real company sheet down
      to header + one blank scaffold row + Grand Total + the
      disclaimer row, without ever writing to the source file.
    - write_roster_rows() places the right participants with the
      right values, is idempotent, and a no-op for an empty
      roster.
    - generate_from_snapshot() reuses
      LearningReport.apply_attendance_updates() unchanged and
      produces the same accumulate-across-runs behavior
      generate() already has - a second technology file adds a
      column without re-writing roster rows or losing the first
      technology's data.
    - regenerate_cycle() refuses a cycle with no snapshot (the
      grandfather protection), and correctly rebuilds a workbook
      from nothing but the database - no original files - a SPOC's
      attendance record is skipped rather than crashing, matching
      SPOCs being excluded from every snapshot.

Usage:
    pytest tests/test_snapshot_report.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import pandas as pd
import pytest
from openpyxl import load_workbook

from config.settings import MASTER_DIR
from lr.db import write_path
from lr.db.models import AttendanceRecord, Participant, ReportingCycleParticipant, Technology
from lr.db.roster_snapshot import capture_snapshot
from lr.db.sandbox_seed import seed_sandbox
from lr.db.sandbox_session import get_sandbox_session
from lr.exporters import snapshot_report
from lr.reports.company_report import CompanyReport

REAL_TEMPLATE = MASTER_DIR / "Company_Layout_Template.xlsx"


@pytest.fixture(autouse=True)
def _fresh_sandbox():
    seed_sandbox()


@pytest.fixture
def slim_path(tmp_path):
    dest = tmp_path / "slim_template.xlsx"
    snapshot_report.slim_template(REAL_TEMPLATE, dest)
    return dest


def _get_participant(session, email: str) -> Participant:
    return session.query(Participant).filter_by(email=email).one()


def test_slim_template_never_touches_the_source():
    source_bytes_before = REAL_TEMPLATE.read_bytes()

    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        snapshot_report.slim_template(REAL_TEMPLATE, Path(tmp) / "slim.xlsx")

    assert REAL_TEMPLATE.read_bytes() == source_bytes_before


def _assert_slimmed_shape(worksheet):
    """
    Header, one blank scaffold row, Grand Total, disclaimer - and
    nothing else, regardless of how many real participants this
    sheet had before slimming. Checks content directly rather than
    worksheet.max_row/.dimensions: openpyxl's delete_rows() shifts
    cell VALUES correctly (verified below) but doesn't always
    shrink its own row-count bookkeeping to match, which is a
    known cosmetic quirk, not a sign anything is actually still
    there.
    """

    assert worksheet.cell(row=1, column=2).value == "Full Name"
    assert worksheet.cell(row=2, column=3).value is None  # scaffold, blank
    assert worksheet.cell(row=3, column=1).value == "Grand Total"
    assert "Disclaimer" in str(worksheet.cell(row=4, column=3).value)

    column_map = CompanyReport.get_column_mapping(worksheet)
    assert CompanyReport.get_participant_rows(worksheet, column_map) == {}

    for row in range(5, worksheet.max_row + 1):
        for column in range(1, worksheet.max_column + 1):
            assert worksheet.cell(row=row, column=column).value is None


def test_slim_template_strips_rows_but_keeps_layout(slim_path):
    workbook = load_workbook(slim_path)

    _assert_slimmed_shape(workbook["Aon"])
    # A sheet with far more original rows (Bosch, ~227 participants)
    # slims down to the exact same shape.
    _assert_slimmed_shape(workbook["Bosch"])


def test_write_roster_rows_places_participants_correctly(slim_path):
    session = get_sandbox_session()

    write_path.get_or_create_reporting_cycle(
        session, cohort="6", phase="2", month="June", year="2026"
    )
    cycle, _ = write_path.get_or_create_reporting_cycle(
        session, cohort="6", phase="2", month="June", year="2026"
    )
    snapshot = capture_snapshot(session, cycle.id)
    aon_rows = [row for row in snapshot if row.company_name == "Aon"]

    workbook = load_workbook(slim_path)
    worksheet = workbook["Aon"]

    snapshot_report.write_roster_rows(worksheet, aon_rows)

    column_map = CompanyReport.get_column_mapping(worksheet)
    participant_rows = CompanyReport.get_participant_rows(worksheet, column_map)

    assert set(participant_rows) == {row.email for row in aon_rows}

    grand_total_row = CompanyReport.find_grand_total_row(worksheet)
    assert grand_total_row == 2 + len(aon_rows)
    assert worksheet.cell(row=grand_total_row, column=1).value == "Grand Total"

    # Scaffold row's style survives onto every inserted row - spot
    # check number_format on the Total Minutes column, which the
    # real template formats distinctly from a plain text cell.
    total_minutes_col = column_map["total minutes"]
    styles = {
        worksheet.cell(row=r, column=total_minutes_col).number_format
        for r in range(2, grand_total_row)
    }
    assert len(styles) == 1  # identical across every roster row

    session.close()


def test_write_roster_rows_is_idempotent_and_handles_empty_roster(slim_path):
    workbook = load_workbook(slim_path)
    worksheet = workbook["Aon"]

    class Fake:
        def __init__(self, name, email, company_name, program_phase):
            self.name, self.email = name, email
            self.company_name, self.program_phase = company_name, program_phase

    people = [Fake("Zed Last", "zed@example.com", "Aon", "Phase 2"),
              Fake("Ann First", "ann@example.com", "Aon", "Phase 2")]

    snapshot_report.write_roster_rows(worksheet, people)
    first_grand_total = CompanyReport.find_grand_total_row(worksheet)

    # Sorted by name: Ann before Zed.
    assert worksheet.cell(row=2, column=3).value == "ann@example.com"
    assert worksheet.cell(row=3, column=3).value == "zed@example.com"

    # Calling again (simulating a second file processed for the
    # same cycle) must not duplicate or re-order anything.
    snapshot_report.write_roster_rows(worksheet, people)
    assert CompanyReport.find_grand_total_row(worksheet) == first_grand_total


def test_write_roster_rows_empty_roster_is_a_no_op(slim_path):
    workbook = load_workbook(slim_path)
    worksheet = workbook["Aon"]

    original_grand_total = CompanyReport.find_grand_total_row(worksheet)

    snapshot_report.write_roster_rows(worksheet, [])

    assert CompanyReport.find_grand_total_row(worksheet) == original_grand_total
    column_map = CompanyReport.get_column_mapping(worksheet)
    assert CompanyReport.get_participant_rows(worksheet, column_map) == {}
    # calculate_totals() must tolerate a worksheet with zero
    # participant rows, exactly like the live pipeline relies on.
    CompanyReport.calculate_totals(worksheet)


def test_generate_from_snapshot_accumulates_across_two_technology_files(
    slim_path, tmp_path
):
    session = get_sandbox_session()

    cycle, _ = write_path.get_or_create_reporting_cycle(
        session, cohort="6", phase="2", month="June", year="2026"
    )
    # generate_from_snapshot() no longer captures a snapshot itself
    # (see its docstring) - the caller decides when, exactly like
    # main.py's is_new_cycle gate.
    capture_snapshot(session, cycle.id)

    output_path = tmp_path / "output.xlsx"

    attendance_df_1 = pd.DataFrame([
        {"email": "asha.menon@aon-seed.example", "attendance_minutes": 45,
         "company": "Aon"},
        {"email": "rohit.verma@aon-seed.example", "attendance_minutes": 30,
         "company": "Aon"},
    ])
    empty = pd.DataFrame(columns=["email"])
    empty_review = pd.DataFrame(columns=["zoom_email", "candidate_email"])
    empty_corrected = pd.DataFrame(columns=["registered_email"])

    snapshot_report.generate_from_snapshot(
        session, cycle.id, slim_path, output_path,
        final_attendance_df=attendance_df_1,
        review_candidates_df=empty_review,
        ignored_df=empty,
        suggestions_df=empty_corrected,
        technology="Cloud Computing",
    )

    workbook = load_workbook(output_path)
    worksheet = workbook["Aon"]
    column_map = CompanyReport.get_column_mapping(worksheet)
    participant_rows = CompanyReport.get_participant_rows(worksheet, column_map)

    # Snapshot membership, not just who's in this file's dataframe -
    # every active non-SPOC Aon participant got a row, even the ones
    # with zero minutes in this particular technology.
    assert "priya.nair@aon-seed.example" in participant_rows
    cc_column = CompanyReport.find_technology_column(column_map, "Cloud Computing")
    asha_row = participant_rows["asha.menon@aon-seed.example"]
    assert worksheet.cell(row=asha_row, column=cc_column).value == 45

    # Second technology file for the SAME cycle: roster rows must
    # not be duplicated, and the first technology's data must survive.
    attendance_df_2 = pd.DataFrame([
        {"email": "asha.menon@aon-seed.example", "attendance_minutes": 20,
         "company": "Aon"},
    ])

    snapshot_report.generate_from_snapshot(
        session, cycle.id, slim_path, output_path,
        final_attendance_df=attendance_df_2,
        review_candidates_df=empty_review,
        ignored_df=empty,
        suggestions_df=empty_corrected,
        technology="RPA",
    )

    workbook = load_workbook(output_path)
    worksheet = workbook["Aon"]
    column_map = CompanyReport.get_column_mapping(worksheet)
    participant_rows = CompanyReport.get_participant_rows(worksheet, column_map)

    assert len(participant_rows) == len(
        [r for r in capture_snapshot(session, cycle.id) if r.company_name == "Aon"]
    )

    cc_column = CompanyReport.find_technology_column(column_map, "Cloud Computing")
    rpa_column = CompanyReport.find_technology_column(column_map, "RPA")
    asha_row = participant_rows["asha.menon@aon-seed.example"]

    assert worksheet.cell(row=asha_row, column=cc_column).value == 45
    assert worksheet.cell(row=asha_row, column=rpa_column).value == 20

    total_minutes_col = column_map["total minutes"]
    assert worksheet.cell(row=asha_row, column=total_minutes_col).value.startswith("=SUM(")

    session.close()


def test_regenerate_rejects_cycle_with_no_snapshot():
    session = get_sandbox_session()

    cycle, _ = write_path.get_or_create_reporting_cycle(
        session, cohort="6", phase="2", month="August", year="2026"
    )

    with pytest.raises(ValueError, match="no roster snapshot"):
        snapshot_report.regenerate_cycle(
            session, cycle.id, "irrelevant-path", "irrelevant-output"
        )

    session.close()


def test_regenerate_rebuilds_purely_from_database(slim_path, tmp_path):
    session = get_sandbox_session()

    cycle, _ = write_path.get_or_create_reporting_cycle(
        session, cohort="6", phase="2", month="June", year="2026"
    )
    snapshot = capture_snapshot(session, cycle.id)

    asha = _get_participant(session, "asha.menon@aon-seed.example")
    rohit = _get_participant(session, "rohit.verma@aon-seed.example")
    vidhita_spoc = _get_participant(session, "vidhita.khanna@aon-seed.example")

    cc = session.query(Technology).filter_by(name="Cloud Computing").one()

    session.add_all([
        AttendanceRecord(
            participant_id=asha.id, technology_id=cc.id,
            reporting_cycle_id=cycle.id, raw_minutes=150,
            status="Present", is_corrected=True,
        ),
        AttendanceRecord(
            participant_id=rohit.id, technology_id=cc.id,
            reporting_cycle_id=cycle.id, raw_minutes=0,
            status="Absent",
        ),
        # A SPOC's record - excluded from every snapshot, must be
        # skipped gracefully rather than crashing regenerate.
        AttendanceRecord(
            participant_id=vidhita_spoc.id, technology_id=cc.id,
            reporting_cycle_id=cycle.id, raw_minutes=999,
            status="Ignored",
        ),
    ])
    session.commit()

    output_path = tmp_path / "regenerated.xlsx"

    summary = snapshot_report.regenerate_cycle(
        session, cycle.id, slim_path, output_path
    )

    assert summary["attendance_records_applied"] == 2
    assert summary["attendance_records_skipped"] == 1

    workbook = load_workbook(output_path)
    worksheet = workbook["Aon"]
    column_map = CompanyReport.get_column_mapping(worksheet)
    participant_rows = CompanyReport.get_participant_rows(worksheet, column_map)

    # Cap applied (Cloud Computing caps at 100) exactly like the
    # live pipeline's own resolve_attendance()/apply_cap() would.
    cc_column = CompanyReport.find_technology_column(column_map, "Cloud Computing")
    asha_row = participant_rows["asha.menon@aon-seed.example"]
    assert worksheet.cell(row=asha_row, column=cc_column).value == 100
    assert worksheet.cell(row=asha_row, column=cc_column).fill.start_color.rgb == "00FFFF00"

    rohit_row = participant_rows["rohit.verma@aon-seed.example"]
    assert worksheet.cell(row=rohit_row, column=cc_column).value == 0

    # The SPOC never got a row at all - snapshot excludes SPOCs.
    assert "vidhita.khanna@aon-seed.example" not in participant_rows

    total_minutes_col = column_map["total minutes"]
    assert worksheet.cell(row=asha_row, column=total_minutes_col).value.startswith("=SUM(")

    session.close()
