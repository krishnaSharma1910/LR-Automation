"""
=========================================================
Learning Report Automation

Module:
    test_cohort_hours.py

Purpose:
    The Total Cohort Hours column (lr/exporters/cohort_hours.py,
    CompanyReport.write_cohort_hours()): earlier months of the same
    cohort and phase, rounded month by month like the reports were,
    plus this month's live Total hours - and still pointing at the
    right cell after unused technology columns are trimmed.

    Sandbox database and throwaway workbooks only.

Usage:
    pytest tests/test_cohort_hours.py -v

Author:
    Krishna Sharma
=========================================================
"""

import pandas as pd
import pytest
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

import main
from config.settings import MASTER_DIR
from lr.db import write_path
from lr.db.models import AttendanceRecord, Participant, Technology
from lr.db.roster_snapshot import capture_snapshot
from lr.db.sandbox_seed import seed_sandbox
from lr.db.sandbox_session import get_sandbox_session
from lr.exporters import snapshot_report
from lr.exporters.cohort_hours import (
    earlier_cycles,
    earlier_hours_by_participant,
    hours_from_minutes,
)
from lr.reports.company_report import COHORT_HOURS_HEADER, CompanyReport

REAL_TEMPLATE = MASTER_DIR / "Company_Layout_Template.xlsx"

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
def slim_path(tmp_path):
    if not REAL_TEMPLATE.exists():
        pytest.skip("real master template not available locally")
    dest = tmp_path / "slim_template.xlsx"
    snapshot_report.slim_template(REAL_TEMPLATE, dest)
    return dest


def _cycle(session, month, year="2026", cohort="6", phase="2"):
    cycle, _ = write_path.get_or_create_reporting_cycle(
        session, cohort=cohort, phase=phase, month=month, year=year
    )
    return cycle


def _participant_id(session, email):
    return session.query(Participant).filter_by(email=email).one().id


def _technology_id(session, name):
    return session.query(Technology).filter_by(name=name).one().id


def _record(session, cycle, email, technology, minutes, status="Present", exact=True):
    session.add(
        AttendanceRecord(
            participant_id=_participant_id(session, email),
            technology_id=_technology_id(session, technology),
            reporting_cycle_id=cycle.id,
            raw_minutes=minutes,
            raw_minutes_is_exact=exact,
            status=status,
        )
    )


def _cohort_cell(worksheet, email):
    column_map = CompanyReport.get_column_mapping(worksheet)
    row = CompanyReport.get_participant_rows(worksheet, column_map)[email]
    return worksheet.cell(
        row=row, column=column_map[COHORT_HOURS_HEADER.lower()]
    ).value


def _total_hours_ref(worksheet, email):
    column_map = CompanyReport.get_column_mapping(worksheet)
    row = CompanyReport.get_participant_rows(worksheet, column_map)[email]
    return f"{get_column_letter(column_map['total hours'])}{row}"


@pytest.mark.parametrize(
    "minutes, hours",
    [(0, 0), (29, 0), (30, 1), (89, 1), (90, 2), (150, 3), (210, 4)],
)
def test_hours_round_halves_up_like_excel(minutes, hours):
    # 150 min = 2.5 h: Excel's ROUND gives 3, Python's round() gives 2.
    assert hours_from_minutes(minutes) == hours


def test_earlier_cycles_are_same_cohort_and_phase_and_strictly_earlier(session):

    june = _cycle(session, "June")
    july = _cycle(session, "July")
    september = _cycle(session, "September")
    _cycle(session, "October")
    _cycle(session, "June", phase="1")
    _cycle(session, "June", cohort="7")
    session.commit()

    assert {c.id for c in earlier_cycles(session, september)} == {june.id, july.id}

    # Regenerating July later still totals only up to July.
    assert {c.id for c in earlier_cycles(session, july)} == {june.id}
    assert earlier_cycles(session, june) == []


def test_earlier_cycles_order_across_a_year_boundary(session):

    november = _cycle(session, "November", year="2026")
    december = _cycle(session, "December", year="2026")
    january = _cycle(session, "January", year="2027")
    session.commit()

    assert {c.id for c in earlier_cycles(session, january)} == {november.id, december.id}
    assert {c.id for c in earlier_cycles(session, december)} == {november.id}


def test_each_month_is_rounded_before_months_are_added(session):

    june = _cycle(session, "June")
    july = _cycle(session, "July")
    september = _cycle(session, "September")

    # 30 min in each month: 1 h + 1 h on the two reports, not
    # round(60 min) = 1 h.
    _record(session, june, ASHA, "Cloud Computing", 30)
    _record(session, july, ASHA, "Cloud Computing", 30)

    # Two technologies in one month are summed before rounding,
    # exactly like that month's Total Minutes -> Total hours.
    _record(session, june, ROHIT, "Cloud Computing", 20)
    _record(session, june, ROHIT, "AI", 20)
    session.commit()

    hours = earlier_hours_by_participant(session, september)

    assert hours[_participant_id(session, ASHA)] == 2
    assert hours[_participant_id(session, ROHIT)] == 1


def test_cap_ignored_and_review_follow_what_each_report_showed(session):

    june = _cycle(session, "June")
    september = _cycle(session, "September")

    # Live record: raw 150, Cloud Computing caps at 100 -> 100 min.
    _record(session, june, ASHA, "Cloud Computing", 150, exact=True)
    # Text cells that the month's SUM() skipped.
    _record(session, june, ASHA, "AI", 999, status="Ignored")
    _record(session, june, ASHA, "IOT", 999, status="Review")
    # Backfilled record: 150 is what that report already showed,
    # so it isn't re-capped.
    _record(session, june, ROHIT, "Cloud Computing", 150, exact=False)
    session.commit()

    hours = earlier_hours_by_participant(session, september)

    assert hours[_participant_id(session, ASHA)] == 2   # 100 min
    assert hours[_participant_id(session, ROHIT)] == 3  # 150 min


def test_write_cohort_hours_adds_column_once_and_points_at_total_hours(slim_path):

    workbook = load_workbook(slim_path)
    worksheet = workbook["Aon"]
    snapshot_report.write_roster_rows(
        worksheet,
        [
            type("Row", (), {"name": n, "email": e, "company_name": "Aon", "program_phase": "Phase 2"})
            for n, e in (("Asha", ASHA), ("Rohit", ROHIT))
        ],
    )
    CompanyReport.calculate_totals(worksheet)

    missing = CompanyReport.write_cohort_hours(worksheet, {ASHA: 7})
    CompanyReport.write_cohort_hours(worksheet, {ASHA: 7})

    headers = [c.value for c in worksheet[1] if c.value is not None]
    assert headers.count(COHORT_HOURS_HEADER) == 1
    assert headers[-2:] == ["Total hours", COHORT_HOURS_HEADER]

    assert _cohort_cell(worksheet, ASHA) == f"=7+{_total_hours_ref(worksheet, ASHA)}"
    assert _cohort_cell(worksheet, ROHIT) == f"=0+{_total_hours_ref(worksheet, ROHIT)}"
    assert missing == {ROHIT}

    column_map = CompanyReport.get_column_mapping(worksheet)
    letter = get_column_letter(column_map[COHORT_HOURS_HEADER.lower()])
    grand_total_row = CompanyReport.find_grand_total_row(worksheet)
    assert worksheet.cell(
        row=grand_total_row, column=column_map[COHORT_HOURS_HEADER.lower()]
    ).value == f"=SUM({letter}2:{letter}3)"

    # Never treated as a technology: not trimmed, not summed into
    # Total Minutes.
    assert column_map[COHORT_HOURS_HEADER.lower()] not in (
        CompanyReport.get_technology_columns(worksheet)
    )


def test_regenerate_writes_cohort_hours_from_earlier_months(session, slim_path, tmp_path):

    june = _cycle(session, "June")
    july = _cycle(session, "July")
    _record(session, june, ASHA, "Cloud Computing", 90)   # 2 h
    _record(session, july, ASHA, "Cloud Computing", 150)  # capped 100 -> 2 h
    session.commit()

    september = _cycle(session, "September")
    capture_snapshot(session, september.id)
    _record(session, september, ASHA, "AI", 60)
    session.commit()

    output_path = tmp_path / "september.xlsx"
    snapshot_report.regenerate_cycle(session, september.id, slim_path, output_path)

    worksheet = load_workbook(output_path)["Aon"]

    # Only AI ran in September, so every other technology column was
    # removed - the formula must point at Total hours' final position.
    assert _cohort_cell(worksheet, ASHA) == f"=4+{_total_hours_ref(worksheet, ASHA)}"
    assert _cohort_cell(worksheet, ROHIT) == f"=0+{_total_hours_ref(worksheet, ROHIT)}"

    # The sheet with no attendance this month still gets the column.
    assert COHORT_HOURS_HEADER.lower() in CompanyReport.get_column_mapping(
        load_workbook(output_path)["Bosch"]
    )


def test_run_batch_rewrites_cohort_hours_after_trimming(session, tmp_path, monkeypatch):

    june = _cycle(session, "June")
    _record(session, june, ASHA, "PLS", 110)  # 2 h
    session.commit()

    cycle_info = {"cohort": "6", "phase": "2", "month": "September", "year": "2026"}

    folder = tmp_path / "batch"
    folder.mkdir()
    (folder / "role-model.csv").write_text("synthetic,placeholder\n")
    output_path = tmp_path / "report.xlsx"

    def process(zoom_file, batch_run_file=None, db_session=None):
        succeeded = main.run_reconciliation_and_report(
            attendance_df=pd.DataFrame(
                [{"Email": ASHA, "Time in Session (minutes)": 72}]
            ),
            technology="Role Model",
            output_path=output_path,
            cycle_info=cycle_info,
            batch_run_file=batch_run_file,
            db_session=db_session,
        )
        return succeeded, (output_path if succeeded else None)

    monkeypatch.setattr(main, "detect_report_type", lambda path: "zoom")
    monkeypatch.setattr(main, "get_session", get_sandbox_session)
    monkeypatch.setattr(main, "write_batch_log", lambda folder, results: None)
    monkeypatch.setattr(main, "process_zoom_report", process)

    results = main.run_batch(folder)
    assert [r["status"] for r in results] == ["success"]

    worksheet = load_workbook(output_path)["Aon"]
    column_map = CompanyReport.get_column_mapping(worksheet)

    assert "pls" not in column_map  # trimmed: no PLS file this run
    assert _cohort_cell(worksheet, ASHA) == f"=2+{_total_hours_ref(worksheet, ASHA)}"
