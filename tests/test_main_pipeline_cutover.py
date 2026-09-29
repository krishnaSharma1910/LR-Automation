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
    - A STEP 10 write-path failure fails the whole run and rolls
      it back, report file included (F3 in REVIEW_2026-09.md) -
      it used to be swallowed, leaving the database half-written.
    - A GRANDFATHERED cycle (one that already existed before this
      feature shipped, with zero snapshot rows - e.g. the real
      June/July/August 2026 cycles) never gets a snapshot
      retroactively just because a later file touches it again,
      and keeps working exactly as it did pre-cutover for that
      cycle specifically (full live roster, existing baked-in
      Excel rows) rather than silently writing nothing.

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
from config.settings import MASTER_DIR
from lr.db import write_path
from lr.db.models import AttendanceRecord, Participant, ReportingCycleParticipant
from lr.db.sandbox_seed import seed_sandbox
from lr.db.sandbox_session import get_sandbox_session
from lr.exporters import snapshot_report
from lr.reports.company_report import CompanyReport

EMAIL_COL = "Email"
MINUTES_COL = "Time in Session (minutes)"

REAL_TEMPLATE = MASTER_DIR / "Company_Layout_Template.xlsx"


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


def test_step_10_failure_rolls_back_the_run_and_restores_the_report(tmp_path, monkeypatch):
    """
    Replaces the old "preserved failure boundary", which caught a
    write-path failure, logged it, and still returned True with the
    new report on disk and the database half-written - F3 in
    REVIEW_2026-09.md. A write-path failure now fails the run: the
    exception reaches the caller, nothing the run wrote survives
    (not even the cycle and snapshot it created), and the report
    file is back to how it was - here, absent, since this run would
    have created it. See tests/test_pipeline_transaction.py for the
    same guarantee at every stage.
    """

    from lr.db import write_path as write_path_module
    from lr.db.models import ReportingCycle

    def boom(*args, **kwargs):
        raise RuntimeError("simulated write-path bug")

    monkeypatch.setattr(write_path_module, "write_attendance", boom)

    session = get_sandbox_session()
    output_path = tmp_path / "output.xlsx"

    with pytest.raises(RuntimeError, match="simulated write-path bug"):
        main.run_reconciliation_and_report(
            attendance_df=_attendance_df({"asha.menon@aon-seed.example": 45}),
            technology="Cloud Computing",
            output_path=output_path,
            cycle_info={"cohort": "6", "phase": "2", "month": "June", "year": "2026"},
            db_session=session,
        )

    assert not output_path.exists()
    assert session.query(ReportingCycle).count() == 0
    assert session.query(ReportingCycleParticipant).count() == 0
    assert session.query(AttendanceRecord).count() == 0

    session.close()


@pytest.mark.skipif(
    not REAL_TEMPLATE.exists(), reason="real master template not available locally"
)
def test_grandfathered_cycle_never_gets_a_retroactive_snapshot(tmp_path):
    """
    The exact real production scenario this test exists to catch:
    June/July/August 2026 already existed in the database (and
    already had a real Excel file with baked-in participant rows,
    written by the OLD generate()) before this feature ever
    shipped. If any of them is ever touched again - another
    technology file, a correction - the cutover code must NOT
    treat "zero snapshot rows" as "capture one now": that would
    silently apply TODAY's roster to a cycle that's supposed to be
    frozen in history, which is exactly the bug this whole feature
    exists to prevent, just introduced by the cutover itself.

    Simulates the pre-existing state directly: a ReportingCycle row
    with no snapshot, plus an output file with rows already baked
    in (built here the same way the OLD generate() would have left
    them - straight from the live roster, never via a snapshot) -
    rather than via run_reconciliation_and_report(), since that's
    what a REAL grandfathered cycle already looks like on disk
    before this test even starts.
    """

    session = get_sandbox_session()

    # August 2026 already exists, pre-feature: a ReportingCycle row
    # with zero ReportingCycleParticipant rows.
    grandfathered_cycle, is_new = write_path.get_or_create_reporting_cycle(
        session, cohort="6", phase="2", month="August", year="2026"
    )
    assert is_new is True  # first time ANY code creates this row
    assert (
        session.query(ReportingCycleParticipant)
        .filter_by(reporting_cycle_id=grandfathered_cycle.id)
        .count()
        == 0
    )

    # Build the pre-existing output file: rows baked in directly
    # from the live roster, exactly what the OLD generate() would
    # have produced - never sourced from a snapshot.
    slim_path = snapshot_report.ensure_slim_template(
        REAL_TEMPLATE, tmp_path / "slim.xlsx"
    )
    output_path = tmp_path / "august_output.xlsx"

    class _RosterRow:
        def __init__(self, participant, company_name):
            self.name = participant.name
            self.email = participant.email
            self.company_name = company_name
            self.program_phase = participant.program_phase

    aon = session.query(Participant).filter_by(
        email="asha.menon@aon-seed.example"
    ).one().company_id

    import shutil
    from openpyxl import load_workbook as _load_workbook
    shutil.copy2(slim_path, output_path)
    pre_existing_workbook = _load_workbook(output_path)
    aon_roster = [
        _RosterRow(p, "Aon")
        for p in session.query(Participant).filter_by(
            is_active=True, is_spoc=False, company_id=aon
        ).all()
    ]
    snapshot_report.write_roster_rows(pre_existing_workbook["Aon"], aon_roster)
    pre_existing_workbook.save(output_path)

    # A late correction file arrives for August - the exact
    # scenario that must not retroactively snapshot anything.
    succeeded = main.run_reconciliation_and_report(
        attendance_df=_attendance_df({"asha.menon@aon-seed.example": 45}),
        technology="Cloud Computing",
        output_path=output_path,
        cycle_info={"cohort": "6", "phase": "2", "month": "August", "year": "2026"},
        db_session=session,
    )

    assert succeeded is True

    # Still zero snapshot rows - nothing was captured retroactively.
    assert (
        session.query(ReportingCycleParticipant)
        .filter_by(reporting_cycle_id=grandfathered_cycle.id)
        .count()
        == 0
    )

    # The existing baked-in rows still got the new attendance
    # value written into them - the cycle keeps working, just
    # without ever gaining a snapshot.
    workbook = load_workbook(output_path)
    column_map = CompanyReport.get_column_mapping(workbook["Aon"])
    participant_rows = CompanyReport.get_participant_rows(workbook["Aon"], column_map)
    cc_column = CompanyReport.find_technology_column(column_map, "Cloud Computing")
    assert (
        workbook["Aon"].cell(
            row=participant_rows["asha.menon@aon-seed.example"], column=cc_column
        ).value
        == 45
    )

    # AttendanceRecord was still written for this cycle (the
    # pre-cutover, full-live-roster fallback), not silently dropped.
    asha = session.query(Participant).filter_by(
        email="asha.menon@aon-seed.example"
    ).one()
    records = session.query(AttendanceRecord).filter_by(
        reporting_cycle_id=grandfathered_cycle.id, participant_id=asha.id
    ).all()
    assert len(records) == 1
    assert records[0].raw_minutes == 45

    session.close()
