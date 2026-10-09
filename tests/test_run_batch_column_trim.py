"""
=========================================================
Learning Report Automation

Module:
    test_run_batch_column_trim.py

Purpose:
    run_batch() must drop every technology column this run had no
    file for at all, from the report it produced - not leave it
    sitting there always-blank (see ARCHITECTURE_CONTRACT.md's
    2026-10 entry). Proves this against the REAL output file
    run_batch() writes, through its own real loop and the real
    CompanyReport.remove_technology_columns()/calculate_totals(),
    with process_zoom_report() monkeypatched only to skip real
    Zoom file parsing - same precedent as
    tests/test_pipeline_transaction.py.

Usage:
    pytest tests/test_run_batch_column_trim.py -v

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
from lr.db.sandbox_seed import seed_sandbox
from lr.db.sandbox_session import get_sandbox_session
from lr.reports.company_report import CompanyReport

CYCLE = {"cohort": "6", "phase": "2", "month": "September", "year": "2026"}


@pytest.fixture(autouse=True)
def _fresh_sandbox():
    seed_sandbox()


def _attendance(rows: dict) -> pd.DataFrame:
    return pd.DataFrame([
        {"Email": email, "Time in Session (minutes)": minutes}
        for email, minutes in rows.items()
    ])


def _run_technology(output_path, technology, rows):
    """A process_zoom_report() stand-in: real pipeline, synthetic
    attendance, caller-chosen technology - the only thing a real
    Zoom file parse would otherwise have decided."""

    def process(zoom_file, batch_run_file=None, db_session=None):
        succeeded = main.run_reconciliation_and_report(
            attendance_df=_attendance(rows),
            technology=technology,
            output_path=output_path,
            cycle_info=CYCLE,
            batch_run_file=batch_run_file,
            db_session=db_session,
        )
        return succeeded, (output_path if succeeded else None)

    return process


def test_a_technology_with_no_file_this_run_is_dropped_not_blanked(tmp_path, monkeypatch):

    folder = tmp_path / "batch"
    folder.mkdir()
    (folder / "cloud-computing.csv").write_text("synthetic,placeholder\n")

    output_path = tmp_path / "report.xlsx"

    monkeypatch.setattr(main, "detect_report_type", lambda path: "zoom")
    monkeypatch.setattr(main, "get_session", get_sandbox_session)
    monkeypatch.setattr(main, "write_batch_log", lambda folder, results: None)
    monkeypatch.setattr(
        main,
        "process_zoom_report",
        _run_technology(
            output_path, "Cloud Computing", {"asha.menon@aon-seed.example": 45}
        ),
    )

    results = main.run_batch(folder)

    assert [r["status"] for r in results] == ["success"]

    workbook = load_workbook(output_path)
    worksheet = workbook["Aon"]
    column_map = CompanyReport.get_column_mapping(worksheet)

    # The one technology this run actually had a file for.
    assert "cloud computing" in column_map

    # Every OTHER technology column is gone entirely - not present,
    # not just zero - including PLS and Role Model, which still
    # resolve to two independent (and otherwise untouched) columns.
    for absent_technology in (
        "rpa", "ai", "bda", "block chain", "cyber security", "iot",
        "speed mentoring", "role model", "pls", "lms",
    ):
        assert absent_technology not in column_map, absent_technology

    # Structural columns and totals survive untouched.
    for structural in ("email id", "full name", "total minutes", "total hours"):
        assert structural in column_map, structural


def test_two_technologies_in_one_run_both_survive_everything_else_drops(tmp_path, monkeypatch):

    folder = tmp_path / "batch"
    folder.mkdir()
    (folder / "pls.csv").write_text("synthetic,placeholder\n")
    (folder / "role-model.csv").write_text("synthetic,placeholder\n")

    output_path = tmp_path / "report.xlsx"

    monkeypatch.setattr(main, "detect_report_type", lambda path: "zoom")
    monkeypatch.setattr(main, "get_session", get_sandbox_session)
    monkeypatch.setattr(main, "write_batch_log", lambda folder, results: None)

    processors = {
        "pls.csv": _run_technology(
            output_path, "PLS", {"asha.menon@aon-seed.example": 100}
        ),
        "role-model.csv": _run_technology(
            output_path, "Role Model", {"rohit.verma@aon-seed.example": 72}
        ),
    }

    def dispatch(zoom_file, batch_run_file=None, db_session=None):
        return processors[zoom_file.name](
            zoom_file, batch_run_file=batch_run_file, db_session=db_session
        )

    monkeypatch.setattr(main, "process_zoom_report", dispatch)

    results = main.run_batch(folder)

    assert [r["status"] for r in results] == ["success", "success"]

    workbook = load_workbook(output_path)
    worksheet = workbook["Aon"]
    column_map = CompanyReport.get_column_mapping(worksheet)
    participant_rows = CompanyReport.get_participant_rows(worksheet, column_map)

    assert "pls" in column_map
    assert "role model" in column_map
    assert "cloud computing" not in column_map
    assert "lms" not in column_map

    pls_column = column_map["pls"]
    role_model_column = column_map["role model"]

    assert (
        worksheet.cell(
            row=participant_rows["asha.menon@aon-seed.example"], column=pls_column
        ).value
        == 100
    )
    assert (
        worksheet.cell(
            row=participant_rows["rohit.verma@aon-seed.example"],
            column=role_model_column,
        ).value
        == 72
    )

    # Grand Total's formulas were recomputed over the surviving
    # columns only, not left stale from the template.
    grand_total_row = CompanyReport.find_grand_total_row(worksheet)
    pls_formula = worksheet.cell(row=grand_total_row, column=pls_column).value
    assert pls_formula.startswith("=SUM(")
