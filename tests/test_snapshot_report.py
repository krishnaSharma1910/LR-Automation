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
    - regenerate_cycle() refuses an invalidated snapshot outright,
      and after a reset/replace correction always rebuilds from
      the CURRENT authoritative version - never a stale version,
      never the live roster - across single and repeated
      replacement (v1->v2->v3) scenarios. See
      ROSTER_SNAPSHOTS.md's production-regenerate task.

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
from lr.db.models import AttendanceRecord, Company, Participant, ReportingCycleParticipant, Technology
from lr.db.roster_snapshot import (
    capture_replacement_snapshot,
    capture_snapshot,
    get_current_snapshot_rows,
    reset_snapshot,
)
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
    if not REAL_TEMPLATE.exists():
        pytest.skip("real master template not available locally")
    dest = tmp_path / "slim_template.xlsx"
    snapshot_report.slim_template(REAL_TEMPLATE, dest)
    return dest


def _get_participant(session, email: str) -> Participant:
    return session.query(Participant).filter_by(email=email).one()


@pytest.mark.skipif(
    not REAL_TEMPLATE.exists(), reason="real master template not available locally"
)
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


def _grand_total_merge_span(worksheet, grand_total_row):
    """(min_col, max_col) of the merged range covering the Grand
    Total row's label, or None if it isn't merged."""

    return next(
        (
            (r.min_col, r.max_col)
            for r in worksheet.merged_cells.ranges
            if r.min_row == grand_total_row and r.max_row == grand_total_row
        ),
        None,
    )


@pytest.mark.parametrize("company", ["Aon", "Blackhawk Network", "Bosch"])
def test_slim_template_relocates_the_grand_total_merge(company, slim_path):
    """Regression test for the "Grand Tota" clipping bug: openpyxl's
    delete_rows() does not shift merged-cell ranges, so the Grand
    Total label's merge (e.g. A12:D12) can be left behind at its old
    row while the label text moves to a new one, leaving the new row
    unmerged and the label visually clipped at column A's default
    width. This asserts the merge actually followed the label."""

    original = load_workbook(REAL_TEMPLATE)
    original_ws = original[company]
    original_gtr = CompanyReport.find_grand_total_row(original_ws)
    original_span = _grand_total_merge_span(original_ws, original_gtr)
    assert original_span is not None  # the real template does merge this row

    slimmed_ws = load_workbook(slim_path)[company]
    slimmed_gtr = CompanyReport.find_grand_total_row(slimmed_ws)
    slimmed_span = _grand_total_merge_span(slimmed_ws, slimmed_gtr)

    assert slimmed_span == original_span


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

    # The merge must have followed the label to its new row (see the
    # "Grand Tota" clipping regression test on slim_template()) -
    # insert_rows() has exactly the same not-my-problem stance on
    # merged ranges as delete_rows() does.
    original_span = _grand_total_merge_span(
        load_workbook(REAL_TEMPLATE)["Aon"],
        CompanyReport.find_grand_total_row(load_workbook(REAL_TEMPLATE)["Aon"]),
    )
    assert _grand_total_merge_span(worksheet, grand_total_row) == original_span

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


def test_full_pipeline_writes_roster_in_roster_order_not_alphabetical(slim_path):
    """
    End-to-end regression test for the real September 2026 bug:
    get_current_snapshot_rows() sorting correctly by roster_order
    wasn't enough on its own - write_roster_rows() used to re-sort
    alphabetically by name on top of that, silently discarding the
    caller's order. This drives the actual pipeline (capture ->
    read -> write) the way generate_from_snapshot() does, with
    roster_order set to the REVERSE of alphabetical, and asserts
    the worksheet ends up in roster_order - not A-Z.
    """

    session = get_sandbox_session()

    aon_id = session.query(Company).filter_by(name="Aon").one().id

    for participant, order in [
        ("asha.menon@aon-seed.example", 2),
        ("rohit.verma@aon-seed.example", 1),
        ("priya.nair@aon-seed.example", 0),
    ]:
        row = session.query(Participant).filter_by(email=participant).one()
        row.company_id = aon_id
        row.roster_order = order

    session.commit()

    cycle, _ = write_path.get_or_create_reporting_cycle(
        session, cohort="6", phase="2", month="June", year="2026"
    )
    capture_snapshot(session, cycle.id)
    snapshot_rows = get_current_snapshot_rows(session, cycle.id)

    workbook = load_workbook(slim_path)
    snapshot_report._write_snapshot_roster(workbook, session, snapshot_rows)

    worksheet = workbook["Aon"]
    column_map = CompanyReport.get_column_mapping(worksheet)
    email_column = column_map["email id"]

    aon_emails_in_sheet_order = [
        worksheet.cell(row=r, column=email_column).value
        for r in range(2, CompanyReport.find_grand_total_row(worksheet))
    ]

    assert aon_emails_in_sheet_order == [
        "priya.nair@aon-seed.example",
        "rohit.verma@aon-seed.example",
        "asha.menon@aon-seed.example",
    ]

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

    # Written in the given order, NOT re-sorted - see
    # write_roster_rows()'s docstring on why alphabetizing here was
    # removed (it discarded the caller's roster_order ordering).
    assert worksheet.cell(row=2, column=3).value == "zed@example.com"
    assert worksheet.cell(row=3, column=3).value == "ann@example.com"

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


def test_regenerate_drops_technology_columns_with_no_attendance_this_cycle(
    slim_path, tmp_path
):
    """
    ARCHITECTURE_CONTRACT.md's 2026-10 entry: a regenerated report
    must not show a technology column for anything this cycle has
    no AttendanceRecord for at all - not even as an always-blank
    column. Only Cloud Computing has any record for this cycle, so
    every other technology (including PLS and Role Model, each
    independent since the same 2026-10 change) should be gone from
    the output entirely, on every sheet, not just the one with the
    data.
    """

    session = get_sandbox_session()

    cycle, _ = write_path.get_or_create_reporting_cycle(
        session, cohort="6", phase="2", month="June", year="2026"
    )
    capture_snapshot(session, cycle.id)

    asha = _get_participant(session, "asha.menon@aon-seed.example")
    cc = session.query(Technology).filter_by(name="Cloud Computing").one()

    session.add(
        AttendanceRecord(
            participant_id=asha.id, technology_id=cc.id,
            reporting_cycle_id=cycle.id, raw_minutes=80,
            status="Present",
        )
    )
    session.commit()

    output_path = tmp_path / "regenerated.xlsx"

    snapshot_report.regenerate_cycle(session, cycle.id, slim_path, output_path)

    workbook = load_workbook(output_path)

    for sheet_name in ("Aon", "Bosch"):  # the sheet with data, and one without

        worksheet = workbook[sheet_name]
        column_map = CompanyReport.get_column_mapping(worksheet)

        assert "cloud computing" in column_map, sheet_name

        for absent in (
            "rpa", "ai", "bda", "block chain", "cyber security", "iot",
            "speed mentoring", "role model", "pls", "lms",
        ):
            assert absent not in column_map, (sheet_name, absent)

        for structural in ("email id", "full name", "total minutes", "total hours"):
            assert structural in column_map, (sheet_name, structural)

    session.close()


def test_regenerate_rejects_an_invalidated_snapshot(tmp_path):
    """
    Regenerate must refuse a reset-but-not-yet-replaced cycle the
    same way generate_from_snapshot() does - no file written, no
    live-roster fallback, no silent recapture. Proves item 5 of
    the production-regenerate task: this is a clean, predictable
    failure, not a crash or a wrong-but-successful rebuild.
    """
    session = get_sandbox_session()

    cycle, _ = write_path.get_or_create_reporting_cycle(
        session, cohort="6", phase="2", month="June", year="2026"
    )
    capture_snapshot(session, cycle.id)
    reset_snapshot(session, cycle.id, actor="pytest", reason="wrong roster")

    output_path = tmp_path / "should_not_exist.xlsx"

    with pytest.raises(snapshot_report.SnapshotInvalidatedError):
        snapshot_report.regenerate_cycle(
            session, cycle.id, "irrelevant-path", output_path
        )

    assert not output_path.exists()

    session.close()


def test_regenerate_after_replacement_uses_the_new_version_not_the_live_roster(
    slim_path, tmp_path
):
    """
    The complete correction flow (ROSTER_SNAPSHOTS.md's production-
    regenerate task, items 4): v1 frozen -> reset -> v1 invalidated
    -> capture replacement -> v2 frozen -> regenerate must rebuild
    from v2, and must NOT fall back to whatever the live roster
    happens to look like at regenerate time - proven by adding a
    brand new live participant AFTER v2 is captured and confirming
    they never appear in the regenerated workbook.
    """
    session = get_sandbox_session()

    cycle, _ = write_path.get_or_create_reporting_cycle(
        session, cohort="6", phase="2", month="June", year="2026"
    )
    v1_rows = capture_snapshot(session, cycle.id)
    v1_aon_count = len([r for r in v1_rows if r.company_name == "Aon"])

    reset_snapshot(session, cycle.id, actor="pytest", reason="missing a participant")
    v2_rows = capture_replacement_snapshot(session, cycle.id, actor="pytest")
    v2_aon_count = len([r for r in v2_rows if r.company_name == "Aon"])

    # capture_replacement_snapshot() captured from the SAME live
    # roster v1 did (nothing changed in between) - so this proves
    # nothing yet on its own. The participant added below, AFTER
    # v2 was captured, is the one that must never show up.
    assert v2_aon_count == v1_aon_count

    aon = session.query(Company).filter_by(name="Aon").one()
    session.add(
        Participant(
            name="Dev New Joiner",
            email="dev.newjoiner@aon-seed.example",
            company_id=aon.id,
            is_spoc=False,
            is_active=True,
            program_phase="Phase 2",
        )
    )
    session.commit()

    output_path = tmp_path / "regenerated_v2.xlsx"

    summary = snapshot_report.regenerate_cycle(
        session, cycle.id, slim_path, output_path
    )

    assert summary["snapshot_participants"] == len(v2_rows)

    workbook = load_workbook(output_path)
    worksheet = workbook["Aon"]
    column_map = CompanyReport.get_column_mapping(worksheet)
    participant_rows = CompanyReport.get_participant_rows(worksheet, column_map)

    assert len(participant_rows) == v2_aon_count
    assert "dev.newjoiner@aon-seed.example" not in participant_rows
    assert set(participant_rows) == {
        row.email for row in v2_rows if row.company_name == "Aon"
    }

    session.close()


def test_regenerate_uses_current_authoritative_version_after_repeated_replacement(
    slim_path, tmp_path
):
    """
    ROSTER_SNAPSHOTS.md's production-regenerate task, item 6: after
    v1 -> invalidated, v2 -> frozen -> invalidated, v3 -> frozen,
    regenerate must use v3 specifically (the CURRENT authoritative
    version), not merely "the highest version number ever created" -
    and v1/v2's rows must remain in the table as historical record,
    never deleted.
    """
    session = get_sandbox_session()

    cycle, _ = write_path.get_or_create_reporting_cycle(
        session, cohort="6", phase="2", month="June", year="2026"
    )
    capture_snapshot(session, cycle.id)  # v1
    reset_snapshot(session, cycle.id, actor="pytest", reason="v1 wrong")
    capture_replacement_snapshot(session, cycle.id, actor="pytest")  # v2
    reset_snapshot(session, cycle.id, actor="pytest", reason="v2 also wrong")
    v3_rows = capture_replacement_snapshot(session, cycle.id, actor="pytest")  # v3

    output_path = tmp_path / "regenerated_v3.xlsx"

    summary = snapshot_report.regenerate_cycle(
        session, cycle.id, slim_path, output_path
    )

    assert summary["snapshot_participants"] == len(v3_rows)

    workbook = load_workbook(output_path)
    worksheet = workbook["Aon"]
    column_map = CompanyReport.get_column_mapping(worksheet)
    participant_rows = CompanyReport.get_participant_rows(worksheet, column_map)

    assert set(participant_rows) == {
        row.email for row in v3_rows if row.company_name == "Aon"
    }

    # v1 and v2 remain queryable historical rows - never deleted.
    all_versions = {
        row.snapshot_version
        for row in session.query(ReportingCycleParticipant)
        .filter_by(reporting_cycle_id=cycle.id)
        .all()
    }
    assert all_versions == {1, 2, 3}

    session.close()
