"""
A technology that runs more than once in a month - November 2026 had
Cyber Security on the 12th and the 27th - keeps each session as its own
AttendanceRecord (told apart by session_date) and its own report
column, "Cyber Security 1" / "Cyber Security 2" in date order. One
session keeps the plain column, exactly as before.

The pipeline tests run run_batch() for real against the sandbox, with
process_zoom_report() replaced only to skip Zoom file parsing (same
precedent as tests/test_run_batch_column_trim.py).
"""

from datetime import date

import pandas as pd
import pytest
from openpyxl import Workbook, load_workbook
from sqlalchemy import select

import main
from lr.db import write_path
from lr.db.models import AttendanceRecord, Participant, ReportingCycle, Technology
from lr.db.sandbox_seed import seed_sandbox
from lr.db.sandbox_session import get_sandbox_session
from lr.metadata.metadata_parser import MetadataParser
from lr.reports.company_report import CompanyReport, base_technology_header

CYCLE = {"cohort": "6", "phase": "2", "month": "November", "year": "2026"}
ASHA = "asha.menon@aon-seed.example"
ROHIT = "rohit.verma@aon-seed.example"


@pytest.fixture(autouse=True)
def _fresh_sandbox():
    seed_sandbox()


def _attendance(rows: dict) -> pd.DataFrame:
    return pd.DataFrame([
        {"Email": email, "Time in Session (minutes)": minutes}
        for email, minutes in rows.items()
    ])


def _session(output_path, technology, session_date, rows):
    """A process_zoom_report() stand-in for one session's file."""

    def process(zoom_file, batch_run_file=None, db_session=None):
        succeeded = main.run_reconciliation_and_report(
            attendance_df=_attendance(rows),
            technology=technology,
            output_path=output_path,
            cycle_info={**CYCLE, "session_date": session_date},
            batch_run_file=batch_run_file,
            db_session=db_session,
        )
        return succeeded, (output_path if succeeded else None)

    return process


def _run(tmp_path, monkeypatch, files: dict):
    """files: filename -> process stand-in, processed in name order."""

    folder = tmp_path / f"batch{len(list(tmp_path.iterdir()))}"
    folder.mkdir()
    for name in files:
        (folder / name).write_text("synthetic,placeholder\n")

    monkeypatch.setattr(main, "detect_report_type", lambda path: "zoom")
    monkeypatch.setattr(main, "get_session", get_sandbox_session)
    monkeypatch.setattr(main, "write_batch_log", lambda folder, results: None)
    monkeypatch.setattr(
        main,
        "process_zoom_report",
        lambda zoom_file, **kwargs: files[zoom_file.name](zoom_file, **kwargs),
    )

    return main.run_batch(folder)


def _aon(output_path):
    worksheet = load_workbook(output_path)["Aon"]
    column_map = CompanyReport.get_column_mapping(worksheet)
    rows = CompanyReport.get_participant_rows(worksheet, column_map)
    return worksheet, column_map, rows


def _cell(output_path, header, email):
    worksheet, column_map, rows = _aon(output_path)
    return worksheet.cell(row=rows[email], column=column_map[header]).value


# ---------------------------------------------------------------- pipeline


def test_two_sessions_get_numbered_columns_in_date_order(tmp_path, monkeypatch):

    output_path = tmp_path / "report.xlsx"

    results = _run(tmp_path, monkeypatch, {
        "a.csv": _session(output_path, "Cyber Security", date(2026, 11, 12), {ASHA: 40}),
        "b.csv": _session(output_path, "Cyber Security", date(2026, 11, 27), {ASHA: 70, ROHIT: 30}),
    })

    assert [r["status"] for r in results] == ["success", "success"]

    _, column_map, _ = _aon(output_path)
    assert "cyber security" not in column_map
    assert column_map["cyber security 2"] == column_map["cyber security 1"] + 1

    assert _cell(output_path, "cyber security 1", ASHA) == 40
    assert _cell(output_path, "cyber security 2", ASHA) == 70
    assert _cell(output_path, "cyber security 1", ROHIT) == 0
    assert _cell(output_path, "cyber security 2", ROHIT) == 30


def test_uploading_the_later_session_first_still_numbers_by_date(tmp_path, monkeypatch):

    output_path = tmp_path / "report.xlsx"

    _run(tmp_path, monkeypatch, {
        "a.csv": _session(output_path, "Cyber Security", date(2026, 11, 27), {ASHA: 70}),
    })
    assert _cell(output_path, "cyber security", ASHA) == 70

    _run(tmp_path, monkeypatch, {
        "b.csv": _session(output_path, "Cyber Security", date(2026, 11, 12), {ASHA: 40}),
    })

    assert _cell(output_path, "cyber security 1", ASHA) == 40
    assert _cell(output_path, "cyber security 2", ASHA) == 70


def test_each_session_is_capped_separately_and_both_count_in_totals(tmp_path, monkeypatch):

    output_path = tmp_path / "report.xlsx"

    _run(tmp_path, monkeypatch, {
        "a.csv": _session(output_path, "Cyber Security", date(2026, 11, 12), {ASHA: 150}),
        "b.csv": _session(output_path, "Cyber Security", date(2026, 11, 27), {ASHA: 95}),
    })

    # Cyber Security's cap is 100 per session.
    assert _cell(output_path, "cyber security 1", ASHA) == 100
    assert _cell(output_path, "cyber security 2", ASHA) == 95

    worksheet, column_map, rows = _aon(output_path)
    total = worksheet.cell(row=rows[ASHA], column=column_map["total minutes"]).value
    for header in ("cyber security 1", "cyber security 2"):
        letter = worksheet.cell(row=1, column=column_map[header]).column_letter
        assert letter in str(total)


def test_re_uploading_a_session_replaces_it_rather_than_adding_one(tmp_path, monkeypatch):

    output_path = tmp_path / "report.xlsx"

    _run(tmp_path, monkeypatch, {
        "a.csv": _session(output_path, "Cyber Security", date(2026, 11, 12), {ASHA: 40}),
    })
    _run(tmp_path, monkeypatch, {
        "a.csv": _session(output_path, "Cyber Security", date(2026, 11, 12), {ASHA: 55}),
    })

    _, column_map, _ = _aon(output_path)
    assert "cyber security" in column_map and "cyber security 1" not in column_map
    assert _cell(output_path, "cyber security", ASHA) == 55


def test_one_session_stored_per_participant_per_session(tmp_path, monkeypatch):

    output_path = tmp_path / "report.xlsx"

    _run(tmp_path, monkeypatch, {
        "a.csv": _session(output_path, "Cyber Security", date(2026, 11, 12), {ASHA: 40}),
        "b.csv": _session(output_path, "Cyber Security", date(2026, 11, 27), {ASHA: 70}),
    })

    session = get_sandbox_session()
    try:
        records = session.execute(
            select(AttendanceRecord)
            .join(Participant, AttendanceRecord.participant_id == Participant.id)
            .join(Technology, AttendanceRecord.technology_id == Technology.id)
            .where(Participant.email == ASHA, Technology.name == "Cyber Security")
        ).scalars().all()
    finally:
        session.close()

    assert sorted((r.session_date, r.raw_minutes) for r in records) == [
        (date(2026, 11, 12), 40), (date(2026, 11, 27), 70),
    ]


def test_other_technologies_keep_their_plain_column(tmp_path, monkeypatch):

    output_path = tmp_path / "report.xlsx"

    _run(tmp_path, monkeypatch, {
        "a.csv": _session(output_path, "Cyber Security", date(2026, 11, 12), {ASHA: 40}),
        "b.csv": _session(output_path, "Cyber Security", date(2026, 11, 27), {ASHA: 70}),
        "c.csv": _session(output_path, "AI", date(2026, 11, 18), {ASHA: 90}),
    })

    _, column_map, _ = _aon(output_path)
    assert "ai" in column_map and "ai 1" not in column_map
    assert _cell(output_path, "ai", ASHA) == 90
    # The run kept Cyber Security's session columns when trimming
    # technologies that had no file.
    assert {"cyber security 1", "cyber security 2"} <= set(column_map)


# ------------------------------------------------------------- write path


def test_undated_records_are_taken_over_by_the_first_dated_file():
    """Records written before sessions existed are undated. Re-uploading
    that month's file must update them, not add a second session."""

    session = get_sandbox_session()
    try:
        cycle, _ = write_path.get_or_create_reporting_cycle(session, **CYCLE)
        technology_lookup = write_path.build_technology_lookup(session)
        participant = session.execute(
            select(Participant).where(Participant.email == ASHA)
        ).scalar_one()
        technology = technology_lookup["cyber security"]

        session.add(AttendanceRecord(
            participant_id=participant.id, technology_id=technology.id,
            reporting_cycle_id=cycle.id, raw_minutes=12, status="Present",
        ))
        session.commit()

        empty = pd.DataFrame(columns=["email"])
        write_path.write_attendance(
            session,
            participant_df=pd.DataFrame([{"email": ASHA, "participant_id": participant.id}]),
            final_attendance_df=pd.DataFrame([{"email": ASHA, "attendance_minutes": 44}]),
            review_candidates_df=pd.DataFrame(),
            ignored_df=empty,
            suggestions_df=pd.DataFrame(),
            technology_name="Cyber Security",
            technology_lookup=technology_lookup,
            reporting_cycle=cycle,
            batch_run_file=None,
            session_date=date(2026, 11, 12),
        )

        records = session.execute(
            select(AttendanceRecord).where(
                AttendanceRecord.participant_id == participant.id,
                AttendanceRecord.technology_id == technology.id,
                AttendanceRecord.reporting_cycle_id == cycle.id,
            )
        ).scalars().all()
    finally:
        session.close()

    assert [(r.session_date, r.raw_minutes) for r in records] == [(date(2026, 11, 12), 44)]


def test_a_blank_cohort_never_creates_a_reporting_cycle():

    session = get_sandbox_session()
    try:
        with pytest.raises(ValueError, match="cohort, phase"):
            write_path.get_or_create_reporting_cycle(
                session, cohort="", phase="", month="November", year="2026"
            )
        assert session.execute(
            select(ReportingCycle).where(ReportingCycle.cohort == "")
        ).first() is None
    finally:
        session.close()


# ----------------------------------------------------- Topic gaps / headers


def _zoom_export(tmp_path, name, topic, start):
    path = tmp_path / name
    path.write_text(
        "﻿Attendee Report\n"
        "Report generated time,30/11/2026 10:36:42 AM\n"
        "Topic,Webinar ID,Actual Start Time,Actual Duration (minutes)\n"
        f'"{topic}",971 3296 8925,"{start}",95\n',
        encoding="utf-8",
    )
    return path


def test_topic_without_month_or_year_takes_both_from_the_session_date(tmp_path):
    # The real 12 November 2026 Cyber Security export.
    metadata = MetadataParser.extract(_zoom_export(
        tmp_path, "a.csv",
        "Nasscom Foundation | WWRT | Cohort 6 Phase 2 | Advanced Tech Webinar | Cybersecurity ",
        "12/11/2026 02:22:31 PM",
    ))

    assert (metadata.month, metadata.year) == ("November", "2026")
    assert metadata.session_date == date(2026, 11, 12)
    assert metadata.month_note.startswith("Topic names no month")


def test_topic_without_a_year_gets_a_plain_note(tmp_path):
    # The real 27 November 2026 Cyber Security export.
    metadata = MetadataParser.extract(_zoom_export(
        tmp_path, "b.csv",
        "WWRT | Advanced Tech Webinar | Cybersecurity | Session 6 | November",
        "27/11/2026 02:26:48 PM",
    ))

    assert (metadata.month, metadata.year) == ("November", "2026")
    assert metadata.month_note == "Topic has no year - used 2026 from the session date (27/11/2026)."
    assert (metadata.cohort, metadata.phase) == ("", "")


def test_missing_cohort_and_phase_come_from_the_rest_of_the_upload(tmp_path):

    files = [
        _zoom_export(tmp_path, "ai.csv", "WWRT Cohort 6-Phase 2 | AI - Session 6 - November 2026", "18/11/2026 02:02:08 PM"),
        _zoom_export(tmp_path, "cs.csv", "WWRT | Advanced Tech Webinar | Cybersecurity | Session 6 | November", "27/11/2026 02:26:48 PM"),
    ]

    assert main._batch_cohort_phase(files) == ("6", "2")


def test_no_cohort_to_borrow_means_the_file_is_skipped_with_a_reason(tmp_path):

    path = _zoom_export(
        tmp_path, "cs.csv",
        "WWRT | Advanced Tech Webinar | Cybersecurity | Session 6 | November",
        "27/11/2026 02:26:48 PM",
    )

    assert main._batch_cohort_phase([path]) is None

    with pytest.raises(main.FileSkipped, match="names no cohort and phase"):
        main.process_zoom_report(path)


def test_disagreeing_files_give_no_cohort_to_borrow(tmp_path):

    files = [
        _zoom_export(tmp_path, "a.csv", "WWRT Cohort 6 Phase 2 | AI - November 2026", "18/11/2026 02:02:08 PM"),
        _zoom_export(tmp_path, "b.csv", "WWRT Cohort 7 Phase 1 | AI - November 2026", "19/11/2026 02:02:08 PM"),
    ]

    assert main._batch_cohort_phase(files) is None


def test_session_headers_belong_to_their_technology():

    assert base_technology_header("Cyber Security 2") == "Cyber Security"
    assert base_technology_header("Cloud Computing ") == "Cloud Computing"
    assert base_technology_header("AI") == "AI"

    workbook = Workbook()
    worksheet = workbook.active
    for column, header in enumerate(
        ["Email ID", "AI", "Cyber Security 1", "Cyber Security 2", "IOT", "Total Minutes"],
        start=1,
    ):
        worksheet.cell(row=1, column=column, value=header)

    CompanyReport.remove_technology_columns(worksheet, keep={"Cyber Security", "AI"})

    assert [c.value for c in worksheet[1]] == [
        "Email ID", "AI", "Cyber Security 1", "Cyber Security 2", "Total Minutes",
    ]
