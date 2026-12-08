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
from lr.exporters import snapshot_report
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


def _cell(header, report=REPORT):
    worksheet = load_workbook(main.OUTPUT_DIR / report)["Aon"]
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


def _update_cycle(cycle_id, **values):
    session = get_sandbox_session()
    try:
        cycle = session.get(ReportingCycle, cycle_id)
        for name, value in values.items():
            setattr(cycle, name, value)
        session.commit()
    finally:
        session.close()


def test_lms_goes_to_the_chosen_cycle_even_when_its_filename_does_not_parse(tmp_path, monkeypatch):
    # The LMS step used to read cohort/phase/month back out of the
    # report's filename - a cleaned-up copy that doesn't always parse
    # back to the cycle's own values.
    cycle_id = _november(tmp_path, monkeypatch)
    _update_cycle(cycle_id, output_filename="November report (renamed).xlsx")

    results = _batch(tmp_path, monkeypatch, {"lms.csv": LMS_CSV}, lms_reporting_cycle_id=cycle_id)

    assert [r["status"] for r in results] == ["success"], results
    assert _cell("lms", "November report (renamed).xlsx") == 75
    assert _cell("ai", "November report (renamed).xlsx") == 50

    # No second November cycle was created for the LMS attendance.
    session = get_sandbox_session()
    try:
        assert session.execute(
            select(ReportingCycle.id).where(ReportingCycle.month == "November")
        ).scalars().all() == [cycle_id]
    finally:
        session.close()


def test_a_report_with_no_cohort_is_refused(tmp_path, monkeypatch):
    session = get_sandbox_session()
    try:
        blank = ReportingCycle(
            cohort="", phase="2", month="November", year="2026",
            output_filename="Learning_Report_CohortUnknownCohort_Phase2_November2026.xlsx",
            snapshot_status="frozen",
        )
        session.add(blank)
        session.commit()
        blank_id = blank.id
    finally:
        session.close()

    results = _batch(tmp_path, monkeypatch, {"lms.csv": LMS_CSV}, lms_reporting_cycle_id=blank_id)

    assert results[0]["status"] == "skipped"
    assert "has no cohort or phase" in results[0]["detail"]


def test_no_rows_for_the_chosen_cohort_says_so(tmp_path, monkeypatch):
    cycle_id = _november(tmp_path, monkeypatch)
    other_cohort = LMS_CSV.replace("Cohort 6", "Cohort 5")

    results = _batch(tmp_path, monkeypatch, {"lms.csv": other_cohort}, lms_reporting_cycle_id=cycle_id)

    assert results[0]["status"] == "skipped"
    assert "No rows in this LMS export are for Cohort 6" in results[0]["detail"]


def test_a_failed_rebuild_keeps_the_old_report_and_says_the_data_was_saved(tmp_path, monkeypatch):
    cycle_id = _november(tmp_path, monkeypatch)
    before = (main.OUTPUT_DIR / REPORT).read_bytes()

    def fail_partway(session, reporting_cycle_id, snapshot_rows, slim_template_path, path):
        from shutil import copy2
        copy2(slim_template_path, path)
        raise RuntimeError("boom")

    monkeypatch.setattr(snapshot_report, "_rebuild_into", fail_partway)

    results = _batch(tmp_path, monkeypatch, {"lms.csv": LMS_CSV}, lms_reporting_cycle_id=cycle_id)

    assert results[0]["status"] == "failed"
    assert "LMS attendance was saved" in results[0]["detail"]
    assert "boom" in results[0]["detail"]
    assert (main.OUTPUT_DIR / REPORT).read_bytes() == before
    assert not list(main.OUTPUT_DIR.glob(".rebuild-*"))


def test_a_report_choice_does_not_change_a_zoom_only_batch(tmp_path, monkeypatch):
    # A choice left selected on the Upload page: this batch has no
    # LMS file, so its column trim must work as usual (keep only
    # this batch's technologies), not keep everything November has.
    cycle_id = _november(tmp_path, monkeypatch)

    results = _batch(
        tmp_path, monkeypatch, {"ai.csv": _zoom("AI", 40)}, lms_reporting_cycle_id=cycle_id
    )

    assert [r["status"] for r in results] == ["success"]
    assert _cell("ai") == 40
    worksheet = load_workbook(main.OUTPUT_DIR / REPORT)["Aon"]
    assert "cloud computing" not in CompanyReport.get_column_mapping(worksheet)


def test_a_stale_report_choice_does_not_refuse_a_zoom_only_upload(monkeypatch):
    monkeypatch.setattr(file_processing_service, "get_session", get_sandbox_session)
    monkeypatch.setattr(main, "detect_report_type", lambda path: "zoom")
    calls = []
    monkeypatch.setattr(
        main, "run_batch", lambda *args, **kwargs: calls.append(kwargs) or []
    )

    file_processing_service.process_uploaded_batch(
        [("Cloud.csv", b"synthetic,placeholder\n")], lms_reporting_cycle_id=999999
    )

    assert calls[0]["lms_reporting_cycle_id"] is None


def test_lms_report_flag_finds_the_cycle_by_its_filename(tmp_path, monkeypatch):
    cycle_id = _november(tmp_path, monkeypatch)

    assert main._cycle_id_for_report(REPORT) == cycle_id
    assert main._cycle_id_for_report(f"data/output/{REPORT}") == cycle_id

    with pytest.raises(ValueError, match=REPORT):
        main._cycle_id_for_report("Learning_Report_Cohort9_Phase9_March2030.xlsx")
