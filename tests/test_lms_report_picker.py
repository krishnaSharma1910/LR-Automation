"""
The LMS export names no month, so on its own it can't tell which
report to join once more than one exists (December 2026: an updated
November LMS file was skipped). The Upload page's "Report for LMS
files" picker sends it to a chosen report (lms_reporting_cycle_id):

- the other technologies already in that report stay, even though
  this batch had no file for them (the end-of-batch column trim
  would otherwise remove them);
- a report missing from disk (Render wipes it on every deploy) is
  rebuilt from the database before LMS is added to it.

Zoom files are stood in for as in tests/test_technology_sessions.py;
the LMS file is a real (synthetic) export through the real parser.
"""

from datetime import date

import pandas as pd
import pytest
from openpyxl import load_workbook
from sqlalchemy import select

import main
from lr.api.services import file_processing_service
from lr.db.models import ReportingCycle
from lr.db.sandbox_seed import seed_sandbox
from lr.db.sandbox_session import get_sandbox_session
from lr.reports.company_report import CompanyReport

CYCLE = {"cohort": "6", "phase": "2", "month": "November", "year": "2026"}
REPORT = "Learning_Report_Cohort6_Phase2_November2026.xlsx"
OTHER_REPORT = "Learning_Report_Cohort6_Phase2_October2026.xlsx"
ASHA = "asha.menon@aon-seed.example"


@pytest.fixture(autouse=True)
def _sandbox(tmp_path, monkeypatch):
    seed_sandbox()
    monkeypatch.setattr(main, "OUTPUT_DIR", tmp_path / "output")
    (tmp_path / "output").mkdir()
    monkeypatch.setattr(main, "get_session", get_sandbox_session)
    monkeypatch.setattr(main, "write_batch_log", lambda folder, results: None)


def _zoom(technology, minutes):
    def process(zoom_file, batch_run_file=None, db_session=None, **kwargs):
        output_path = main.OUTPUT_DIR / REPORT
        succeeded = main.run_reconciliation_and_report(
            attendance_df=pd.DataFrame(
                [{"Email": ASHA, "Time in Session (minutes)": minutes}]
            ),
            technology=technology,
            output_path=output_path,
            cycle_info={**CYCLE, "session_date": date(2026, 11, 12)},
            batch_run_file=batch_run_file,
            db_session=db_session,
        )
        return succeeded, (output_path if succeeded else None)

    return process


LMS_CSV = (
    'SNo,Name,Email,"Batch Name",Module,"Duration (HH:mm:ss)"\n'
    f'1,"Asha Menon",{ASHA},"WWRT Cohort 6 | Phase 2 | AON","Module 1",01:15:00\n'
)


def _batch(tmp_path, monkeypatch, files, lms_reporting_cycle_id=None):
    folder = tmp_path / f"batch{len(list(tmp_path.iterdir()))}"
    folder.mkdir()
    zoom = {}
    for name, content in files.items():
        if isinstance(content, str):
            (folder / name).write_text(content, encoding="utf-8")
        else:
            (folder / name).write_text("synthetic,placeholder\n")
            zoom[name] = content

    monkeypatch.setattr(
        main, "detect_report_type",
        lambda path: "zoom" if path.name in zoom else "lms",
    )
    monkeypatch.setattr(
        main, "process_zoom_report",
        lambda zoom_file, **kwargs: zoom[zoom_file.name](zoom_file, **kwargs),
    )

    return main.run_batch(folder, lms_reporting_cycle_id=lms_reporting_cycle_id)


def _november(tmp_path, monkeypatch) -> int:
    results = _batch(tmp_path, monkeypatch, {
        "ai.csv": _zoom("AI", 50),
        "cloud.csv": _zoom("Cloud Computing", 60),
    })
    assert [r["status"] for r in results] == ["success", "success"]

    session = get_sandbox_session()
    try:
        return session.execute(
            select(ReportingCycle.id).where(ReportingCycle.month == "November")
        ).scalar_one()
    finally:
        session.close()


def _cell(header):
    worksheet = load_workbook(main.OUTPUT_DIR / REPORT)["Aon"]
    column_map = CompanyReport.get_column_mapping(worksheet)
    row = CompanyReport.get_participant_rows(worksheet, column_map)[ASHA]
    return worksheet.cell(row=row, column=column_map[header]).value


def test_lms_alone_goes_to_the_chosen_report_and_keeps_its_other_columns(tmp_path, monkeypatch):
    cycle_id = _november(tmp_path, monkeypatch)
    # A second month on disk: without the picker, LMS can't choose.
    (main.OUTPUT_DIR / OTHER_REPORT).write_bytes((main.OUTPUT_DIR / REPORT).read_bytes())

    results = _batch(tmp_path, monkeypatch, {"lms.csv": LMS_CSV}, lms_reporting_cycle_id=cycle_id)

    assert [r["status"] for r in results] == ["success"], results
    assert _cell("lms") == 75
    assert _cell("ai") == 50
    assert _cell("cloud computing") == 60


def test_a_report_missing_from_disk_is_rebuilt_before_lms_is_added(tmp_path, monkeypatch):
    cycle_id = _november(tmp_path, monkeypatch)
    (main.OUTPUT_DIR / REPORT).unlink()

    results = _batch(tmp_path, monkeypatch, {"lms.csv": LMS_CSV}, lms_reporting_cycle_id=cycle_id)

    assert [r["status"] for r in results] == ["success"], results
    assert _cell("lms") == 75
    assert _cell("ai") == 50
    assert _cell("cloud computing") == 60


def test_without_a_choice_lms_alone_is_skipped_and_points_at_the_picker(tmp_path, monkeypatch):
    _november(tmp_path, monkeypatch)
    (main.OUTPUT_DIR / OTHER_REPORT).write_bytes((main.OUTPUT_DIR / REPORT).read_bytes())

    results = _batch(tmp_path, monkeypatch, {"lms.csv": LMS_CSV})

    assert results[0]["status"] == "skipped"
    assert "Report for LMS files" in results[0]["detail"]


def test_a_report_that_does_not_exist_is_refused_before_processing(monkeypatch):
    monkeypatch.setattr(file_processing_service, "get_session", get_sandbox_session)
    monkeypatch.setattr(
        main, "run_batch",
        lambda *args, **kwargs: pytest.fail("nothing should be processed"),
    )

    with pytest.raises(file_processing_service.UnknownLmsReportError):
        file_processing_service.process_uploaded_batch(
            [("LMS November.csv", LMS_CSV.encode())], lms_reporting_cycle_id=999999
        )
