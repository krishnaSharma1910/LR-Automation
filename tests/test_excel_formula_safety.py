"""
=========================================================
Learning Report Automation

Module:
    test_excel_formula_safety.py

Purpose:
    F2 in REVIEW_2026-09.md: a value from outside (a name, an
    email, a Zoom display name, a company name) must land in a
    workbook as TEXT that displays exactly as given - never as a
    formula Excel evaluates on open. Covers the helper itself
    (lr/exporters/excel_safety.py) and both exporters that write
    such values: the Deep Mentoring workbook (every sheet) and the
    monthly report's roster rows (lr/exporters/snapshot_report.py).

    Every value here is synthetic. No database needed.

Usage:
    pytest tests/test_excel_formula_safety.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import re
import shutil
import zipfile
from pathlib import Path
from types import SimpleNamespace

import openpyxl
import pytest

from config.settings import MASTER_DIR
from lr.deep_mentoring.workbook import build_workbook
from lr.exporters.excel_safety import write_cell
from lr.exporters.snapshot_report import write_roster_rows

# The four the review asked for, plus the other characters Excel
# treats specially at the start of a cell, an error-code lookalike
# (openpyxl turns "#N/A" into an error cell), and a live-link
# payload of the kind a Zoom display name can carry.
HOSTILE = [
    "=1+1",
    "+SUM(A1)",
    "-2",
    "@x",
    "\t=1+1",
    "#N/A",
    '=HYPERLINK("https://attacker.example/x","Open")',
]

COMMITTED_SLIM_TEMPLATE = MASTER_DIR / "Company_Layout_Template.slim.xlsx"


def _formula_elements(path: Path) -> int:
    """Counts <f> (formula) elements across every sheet in the
    saved file - checked in the raw XML, independently of how
    openpyxl reads it back."""

    with zipfile.ZipFile(path) as archive:
        return sum(
            len(re.findall(rb"<f[ >]", archive.read(name)))
            for name in archive.namelist()
            if name.startswith("xl/worksheets/sheet")
        )


def _all_cells(path: Path):
    workbook = openpyxl.load_workbook(path)
    for worksheet in workbook:
        for row in worksheet.iter_rows():
            for cell in row:
                if cell.value is not None:
                    yield worksheet.title, cell


# ---------------------------------------------------------
# The helper
# ---------------------------------------------------------

def test_hostile_values_round_trip_as_exact_text(tmp_path):

    path = tmp_path / "helper.xlsx"
    workbook = openpyxl.Workbook()
    worksheet = workbook.active

    for row, value in enumerate(HOSTILE, start=1):
        write_cell(worksheet, row, 1, value)

    workbook.save(path)

    reopened = openpyxl.load_workbook(path).active

    for row, value in enumerate(HOSTILE, start=1):
        cell = reopened.cell(row=row, column=1)
        assert cell.data_type == "s", (value, cell.data_type)
        assert cell.value == value  # nothing added: no apostrophe, no prefix

    assert _formula_elements(path) == 0


def test_a_leading_carriage_return_is_text_but_reads_back_as_a_line_feed(tmp_path):
    """The one value that doesn't come back byte-for-byte: XML reads
    a raw CR as LF (see excel_safety.py). It is still never a
    formula - that is the part that matters."""

    path = tmp_path / "cr.xlsx"
    workbook = openpyxl.Workbook()
    write_cell(workbook.active, 1, 1, "\r=1+1")
    workbook.save(path)

    cell = openpyxl.load_workbook(path).active["A1"]
    assert cell.data_type == "s"
    assert cell.value in ("\r=1+1", "\n=1+1")
    assert _formula_elements(path) == 0


def test_non_strings_are_written_unchanged(tmp_path):

    path = tmp_path / "numbers.xlsx"
    workbook = openpyxl.Workbook()
    worksheet = workbook.active
    write_cell(worksheet, 1, 1, 42)
    write_cell(worksheet, 2, 1, 7.5)
    write_cell(worksheet, 3, 1, None)
    workbook.save(path)

    reopened = openpyxl.load_workbook(path).active
    assert (reopened["A1"].value, reopened["A1"].data_type) == (42, "n")
    assert (reopened["A2"].value, reopened["A2"].data_type) == (7.5, "n")
    assert reopened["A3"].value is None


# ---------------------------------------------------------
# Deep Mentoring workbook - every sheet
# ---------------------------------------------------------

def _dm_roster_row(value: str, index: int) -> dict:
    return {
        "name": value,
        "email": f"{value}-{index}@example-test.com",
        "technology": value,
        "group": value,
        "link_method": "exact_email",
        "link_score": 1.0,
        "link_note": value,
        "linked_name": value,
        "linked_email": value,
        "linked_company_name": value,
        "linked_worksheet_name": "Synthetic Co",
    }


def test_the_deep_mentoring_workbook_never_writes_a_formula(tmp_path):

    roster_rows = [_dm_roster_row(value, index) for index, value in enumerate(HOSTILE)]
    group = HOSTILE[0]

    review_rows = [
        {
            "kind": "zoom_attendee", "group": value, "session": 1,
            "raw_name": value, "raw_email": value, "minutes": 30,
            "candidates": [
                {"candidate_name": value, "candidate_email": value, "score": 0.5},
            ],
            "reason": value,
        }
        for value in HOSTILE
    ]
    warning_rows = [{"type": value, "group": value, "detail": value} for value in HOSTILE]

    path = tmp_path / "dm.xlsx"

    build_workbook(
        roster_rows, [1], {(group, 1): {roster_rows[0]["email"]: 30}},
        {group: {1}}, review_rows, warning_rows, path,
    )

    assert _formula_elements(path) == 0

    cells = list(_all_cells(path))
    sheets = {title for title, _ in cells}
    assert {"Roster Links", "Main", "Synthetic Co", "Review", "Warnings"} <= sheets

    # Every hostile value shows up, exactly, on every sheet, as text.
    for sheet in ("Roster Links", "Main", "Synthetic Co", "Review", "Warnings"):
        texts = {cell.value for title, cell in cells if title == sheet and cell.data_type == "s"}
        for value in HOSTILE:
            assert value in texts, (sheet, value)

    assert all(cell.data_type != "f" for _, cell in cells)


# ---------------------------------------------------------
# Monthly report - roster rows written from the snapshot
# ---------------------------------------------------------

def test_the_monthly_report_roster_rows_never_write_a_formula(tmp_path):
    """
    Uses the committed slim template, so this runs on a fresh
    clone (the raw template the other snapshot tests need is
    gitignored).

    One participant per company sheet, one hostile value each:
    with more than two rows per sheet, write_roster_rows() leaves
    stray merged ranges over some roster cells on some sheets - a
    separate, pre-existing layout bug that hides a cell's value
    whatever it contains. Keeping to one row keeps this test about
    formulas only.
    """

    path = tmp_path / "report.xlsx"
    shutil.copy(COMMITTED_SLIM_TEMPLATE, path)

    workbook = openpyxl.load_workbook(path)
    sheets = workbook.worksheets[: len(HOSTILE)]
    assert len(sheets) == len(HOSTILE)

    for worksheet, value in zip(sheets, HOSTILE):
        write_roster_rows(worksheet, [
            SimpleNamespace(name=value, email=value, company_name=value, program_phase=value),
        ])

    workbook.save(path)

    assert _formula_elements(path) == 0

    reopened = openpyxl.load_workbook(path)

    for worksheet, value in zip(sheets, HOSTILE):
        row = [cell for cell in reopened[worksheet.title][2] if cell.value is not None]
        # sno, then name, email, company and phase - all four the
        # exact original text, stored as text.
        assert [cell.value for cell in row[1:5]] == [value] * 4, worksheet.title
        assert all(cell.data_type == "s" for cell in row[1:5]), worksheet.title


def test_the_committed_template_is_available():
    assert COMMITTED_SLIM_TEMPLATE.is_file()
