"""
=========================================================
Learning Report Automation

Module:
    test_pls_role_model_split.py

Purpose:
    Regression test for the real September 2026 production bug:
    PLS and Role Model shared one Technology row (via
    TechnologyAlias) and one report column, on the assumption that
    only one of them was ever scheduled in a given month. Both ran
    in the same cycle that month - whichever file was processed
    second silently overwrote every AttendanceRecord (and Excel
    cell) the first file had just written, for every participant,
    not just ones who attended both. PLS's data was lost entirely.

    Proves the fix end to end, through main.py's real
    run_reconciliation_and_report() against the real committed
    slim template (not a synthetic fixture) - this is as close to
    the real September run as a test can get without live data:
    PLS and Role Model each land in their own column, each in
    their own AttendanceRecord row under a distinct technology_id,
    and neither overwrites the other regardless of processing
    order.

Usage:
    pytest tests/test_pls_role_model_split.py -v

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
from lr.db.models import AttendanceRecord, Participant
from lr.db.sandbox_seed import seed_sandbox
from lr.db.sandbox_session import get_sandbox_session
from lr.reports.company_report import CompanyReport

EMAIL_COL = "Email"
MINUTES_COL = "Time in Session (minutes)"

# Both real Aon seed participants (lr/db/sandbox_seed.py).
PLS_ATTENDEE = "asha.menon@aon-seed.example"
ROLE_MODEL_ATTENDEE = "rohit.verma@aon-seed.example"

CYCLE_INFO = {"cohort": "6", "phase": "2", "month": "September", "year": "2026"}


@pytest.fixture(autouse=True)
def _fresh_sandbox():
    seed_sandbox()


def _attendance_df(rows: dict[str, int]) -> pd.DataFrame:
    return pd.DataFrame(
        [{EMAIL_COL: email, MINUTES_COL: minutes} for email, minutes in rows.items()]
    )


def _participant_id(session, email: str) -> int:
    return session.query(Participant).filter_by(email=email).one().id


def test_pls_and_role_model_both_survive_in_the_same_cycle(tmp_path):
    session = get_sandbox_session()
    output_path = tmp_path / "september_output.xlsx"

    main.run_reconciliation_and_report(
        attendance_df=_attendance_df({PLS_ATTENDEE: 100}),
        technology="PLS",
        output_path=output_path,
        cycle_info=CYCLE_INFO,
        db_session=session,
    )

    main.run_reconciliation_and_report(
        attendance_df=_attendance_df({ROLE_MODEL_ATTENDEE: 72}),
        technology="Role Model",
        output_path=output_path,
        cycle_info=CYCLE_INFO,
        db_session=session,
    )

    workbook = load_workbook(output_path)
    worksheet = workbook["Aon"]
    column_map = CompanyReport.get_column_mapping(worksheet)
    participant_rows = CompanyReport.get_participant_rows(worksheet, column_map)

    pls_column = CompanyReport.find_technology_column(column_map, "PLS")
    role_model_column = CompanyReport.find_technology_column(column_map, "Role Model")

    assert pls_column is not None, "No 'PLS' column found - the template fix is missing"
    assert role_model_column is not None
    # The actual September bug: before the fix, these resolved to
    # the exact same column via TECHNOLOGY_COLUMN_ALIASES.
    assert pls_column != role_model_column

    pls_row = participant_rows[PLS_ATTENDEE]
    role_model_row = participant_rows[ROLE_MODEL_ATTENDEE]

    # PLS's own value survived - this is exactly what September lost.
    assert worksheet.cell(row=pls_row, column=pls_column).value == 100
    # Role Model's own value survived independently.
    assert worksheet.cell(row=role_model_row, column=role_model_column).value == 72

    # Someone who only attended PLS correctly shows 0 for Role
    # Model specifically (they really weren't in that session) -
    # never a side effect of PLS's write being clobbered.
    assert worksheet.cell(row=pls_row, column=role_model_column).value == 0
    assert worksheet.cell(row=role_model_row, column=pls_column).value == 0

    # Two distinct technology_id values, not one shared row. Each
    # of the two participants now has TWO AttendanceRecord rows
    # (one per technology, since write_attendance() writes one for
    # every active participant, not just this file's attendees) -
    # filtering on participant_id alone would match both, so this
    # pins down the one row that actually carries each file's data.
    pls_id = _participant_id(session, PLS_ATTENDEE)
    role_model_id = _participant_id(session, ROLE_MODEL_ATTENDEE)

    pls_record = session.query(AttendanceRecord).filter_by(
        participant_id=pls_id, raw_minutes=100
    ).one()
    role_model_record = session.query(AttendanceRecord).filter_by(
        participant_id=role_model_id, raw_minutes=72
    ).one()

    assert pls_record.technology_id != role_model_record.technology_id

    session.close()


def test_processing_order_does_not_matter(tmp_path):
    """Same two files, Role Model first this time - proves the fix
    isn't order-dependent (the original bug meant whichever file
    ran SECOND won, so the order itself was never really the point -
    but a fix that only works one way round would still be wrong)."""

    session = get_sandbox_session()
    output_path = tmp_path / "september_output_reordered.xlsx"

    main.run_reconciliation_and_report(
        attendance_df=_attendance_df({ROLE_MODEL_ATTENDEE: 72}),
        technology="Role Model",
        output_path=output_path,
        cycle_info=CYCLE_INFO,
        db_session=session,
    )

    main.run_reconciliation_and_report(
        attendance_df=_attendance_df({PLS_ATTENDEE: 100}),
        technology="PLS",
        output_path=output_path,
        cycle_info=CYCLE_INFO,
        db_session=session,
    )

    workbook = load_workbook(output_path)
    worksheet = workbook["Aon"]
    column_map = CompanyReport.get_column_mapping(worksheet)
    participant_rows = CompanyReport.get_participant_rows(worksheet, column_map)

    pls_column = CompanyReport.find_technology_column(column_map, "PLS")
    role_model_column = CompanyReport.find_technology_column(column_map, "Role Model")

    assert (
        worksheet.cell(
            row=participant_rows[ROLE_MODEL_ATTENDEE], column=role_model_column
        ).value
        == 72
    )
    assert (
        worksheet.cell(row=participant_rows[PLS_ATTENDEE], column=pls_column).value
        == 100
    )

    session.close()
