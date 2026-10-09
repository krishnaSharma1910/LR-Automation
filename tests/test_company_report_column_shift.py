"""
=========================================================
Learning Report Automation

Module:
    test_company_report_column_shift.py

Purpose:
    openpyxl's insert_cols()/delete_cols() do not shift merged-cell
    ranges, the column-axis twin of the bug already fixed for row
    insert/delete (ARCHITECTURE_CONTRACT.md, 2026-09-29). Found
    while giving PLS and Role Model each their own report column
    (2026-10): two real company sheets have a disclaimer-row merge
    sitting exactly where the new column needs to go.

    Proves CompanyReport.insert_technology_column() and
    remove_technology_columns() (lr/reports/company_report.py)
    shift every affected merge correctly, using a synthetic fixture
    shaped like the real template rather than the real file - this
    needs no real master template to run anywhere, including CI.

Usage:
    pytest tests/test_company_report_column_shift.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

from config.settings import MASTER_DIR
from lr.reports.company_report import CompanyReport

REAL_TEMPLATE = MASTER_DIR / "Company_Layout_Template.xlsx"

HEADERS = [
    "Sno", "Full Name", "Email ID", "Organization Name", "Program Phase",
    "Cloud Computing", "RPA", "AI", "Role Model", "LMS",
    "Total Minutes", "Total hours",
]


def _build_fixture() -> Workbook:
    """
    Shaped like the real template: a header merge well to the
    left (A3:D3-equivalent, here A2:D2), a disclaimer merge sitting
    exactly where a new column needs to go (columns 10-11 - "LMS"
    and "Total Minutes", matching the real O:P disclaimer merges on
    Broadridge/Siemens Technology and Services), and a couple of
    participant rows with distinguishable values in every column so
    a shift is easy to spot.
    """

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "SyntheticCo"

    for col, header in enumerate(HEADERS, start=1):
        worksheet.cell(row=1, column=col, value=header)

    worksheet.cell(row=2, column=2, value="Note about the header")
    worksheet.merge_cells(start_row=2, start_column=1, end_row=2, end_column=4)

    worksheet.cell(row=3, column=2, value="Alice")
    worksheet.cell(row=3, column=6, value=10)  # Cloud Computing
    worksheet.cell(row=3, column=9, value=20)  # Role Model

    worksheet.cell(row=4, column=2, value="Bob")
    worksheet.cell(row=4, column=6, value=30)
    worksheet.cell(row=4, column=9, value=40)

    worksheet.cell(row=5, column=1, value="Grand Total")

    # The disclaimer merge, straddling nothing (entirely at/after
    # where the new column will be inserted - columns J-K, "LMS"
    # and "Total Minutes") - the exact shape found on the real
    # Broadridge/Siemens Technology and Services sheets.
    worksheet.cell(row=6, column=10, value="Disclaimer: minutes vs hours.")
    worksheet.merge_cells(start_row=6, start_column=10, end_row=6, end_column=11)

    return workbook


def _headers(worksheet) -> list:
    return [cell.value for cell in worksheet[1]]


def test_insert_technology_column_shifts_headers_and_data():

    workbook = _build_fixture()
    worksheet = workbook.active

    inserted_at = CompanyReport.insert_technology_column(
        worksheet, after_header="Role Model", new_header="PLS"
    )

    assert inserted_at == 10  # right after Role Model (col 9)
    assert _headers(worksheet) == [
        "Sno", "Full Name", "Email ID", "Organization Name", "Program Phase",
        "Cloud Computing", "RPA", "AI", "Role Model", "PLS", "LMS",
        "Total Minutes", "Total hours",
    ]

    # Everything that existed shifted right by exactly one past the
    # insertion point; nothing before it moved.
    assert worksheet.cell(row=3, column=6).value == 10  # Cloud Computing, untouched
    assert worksheet.cell(row=3, column=9).value == 20  # Role Model, untouched
    assert worksheet.cell(row=3, column=10).value is None  # new PLS column, blank
    assert worksheet.cell(row=4, column=10).value is None
    assert worksheet.cell(row=5, column=1).value == "Grand Total"  # row untouched


def test_insert_technology_column_shifts_a_merge_sitting_at_the_boundary():

    workbook = _build_fixture()
    worksheet = workbook.active

    CompanyReport.insert_technology_column(
        worksheet, after_header="Role Model", new_header="PLS"
    )

    ranges = {str(mr) for mr in worksheet.merged_cells.ranges}

    # The disclaimer merge (was J6:K6, "LMS":"Total Minutes") moved
    # one column right along with the columns it was labeling -
    # the exact shift a naive insert_cols() would NOT make.
    assert "K6:L6" in ranges
    assert "J6:K6" not in ranges
    assert worksheet.cell(row=6, column=11).value == "Disclaimer: minutes vs hours."
    assert worksheet.cell(row=6, column=10).value is None  # old anchor, now PLS's row


def test_insert_technology_column_leaves_a_merge_before_the_boundary_alone():

    workbook = _build_fixture()
    worksheet = workbook.active

    CompanyReport.insert_technology_column(
        worksheet, after_header="Role Model", new_header="PLS"
    )

    ranges = {str(mr) for mr in worksheet.merged_cells.ranges}

    # The header merge (A2:D2) is entirely left of the insertion
    # point - untouched, not shifted.
    assert "A2:D2" in ranges


def test_insert_technology_column_copies_style_from_its_neighbor():

    workbook = _build_fixture()
    worksheet = workbook.active

    role_model_header = worksheet.cell(row=1, column=9)
    role_model_header.font = Font(bold=True)

    CompanyReport.insert_technology_column(
        worksheet, after_header="Role Model", new_header="PLS"
    )

    pls_header = worksheet.cell(row=1, column=10)
    assert pls_header.value == "PLS"
    assert pls_header.font.bold is True


def test_insert_technology_column_raises_when_the_anchor_is_missing():

    workbook = _build_fixture()
    worksheet = workbook.active

    with pytest.raises(ValueError, match="no 'Speed Mentoring' column"):
        CompanyReport.insert_technology_column(
            worksheet, after_header="Speed Mentoring", new_header="PLS"
        )


def test_remove_technology_columns_deletes_unkept_ones_and_shifts_merges():

    workbook = _build_fixture()
    worksheet = workbook.active

    removed = CompanyReport.remove_technology_columns(
        worksheet, keep={"Role Model"}
    )

    # Cloud Computing, RPA, AI, LMS removed - Role Model kept.
    assert removed == 4
    assert _headers(worksheet) == [
        "Sno", "Full Name", "Email ID", "Organization Name", "Program Phase",
        "Role Model", "Total Minutes", "Total hours",
    ]

    # Role Model's own data moved left with its column, not lost.
    assert worksheet.cell(row=3, column=6).value == 20
    assert worksheet.cell(row=4, column=6).value == 40

    # The disclaimer merge originally spanned LMS:Total Minutes
    # (columns 10-11). LMS (its own anchor column) is one of the
    # deleted columns, so only Total Minutes' single cell survives
    # - it lands at new column 7 (Cloud Computing, RPA, AI, LMS all
    # sat before or at the old anchor) as a plain, unmerged cell
    # with the disclaimer's value and style carried over, not lost
    # along with the column that used to hold it.
    assert worksheet.cell(row=6, column=7).value == "Disclaimer: minutes vs hours."
    assert not any(
        merged_range.min_row <= 6 <= merged_range.max_row
        for merged_range in worksheet.merged_cells.ranges
    )


def test_remove_technology_columns_keeps_everything_when_nothing_is_removed():

    workbook = _build_fixture()
    worksheet = workbook.active

    removed = CompanyReport.remove_technology_columns(
        worksheet, keep={"Cloud Computing", "RPA", "AI", "Role Model", "LMS"}
    )

    assert removed == 0
    assert _headers(worksheet) == HEADERS


def test_remove_technology_columns_matches_header_case_and_whitespace_insensitively():

    workbook = _build_fixture()
    worksheet = workbook.active
    worksheet.cell(row=1, column=9, value=" role model ")  # untrimmed, mixed case

    removed = CompanyReport.remove_technology_columns(
        worksheet, keep={"ROLE MODEL"}
    )

    assert removed == 4
    assert worksheet.cell(row=1, column=6).value == " role model "


@pytest.mark.skipif(
    not REAL_TEMPLATE.exists(), reason="real master template not available locally"
)
def test_the_real_template_has_no_column_merge_straddling_the_pls_insertion_point():
    """
    insert_technology_column()'s merge-shift only looks at a
    captured span's LEFT edge (min_col), mirroring
    snapshot_report.py's row-axis fix exactly - a merge that starts
    BEFORE the insertion point and ends at or after it would be
    silently left at its old position instead of being correctly
    widened or clipped. Confirmed this can't happen against the
    real template: every sheet's merges sit either entirely left of
    "Role Model" (the header/identity area) or entirely at/after it
    (the two disclaimer rows) - never straddling.
    """

    workbook = load_workbook(REAL_TEMPLATE)

    straddling = []

    for worksheet in workbook.worksheets:

        column_map = CompanyReport.get_column_mapping(worksheet)
        role_model_col = column_map.get("role model")

        if role_model_col is None:
            continue

        boundary = role_model_col + 1

        for merged_range in worksheet.merged_cells.ranges:
            if merged_range.min_col < boundary <= merged_range.max_col:
                straddling.append((worksheet.title, str(merged_range)))

    assert straddling == []

    workbook.close()


@pytest.mark.skipif(
    not REAL_TEMPLATE.exists(), reason="real master template not available locally"
)
def test_insert_technology_column_on_every_real_sheet(tmp_path):
    """
    Local-only dry run against every one of the 25 real company
    sheets (not just the two with a disclaimer merge) - confirms
    the insertion is safe everywhere, not just on the sheets this
    fix was specifically found on.

    Inserts after "Speed Mentoring", not "Role Model": the real
    template already has its own real "PLS" column now (this fix
    having already been applied to it - see
    ARCHITECTURE_CONTRACT.md's 2026-10 entry), so inserting another
    one there would collide with it rather than testing anything
    useful. The clearly-synthetic header name makes that obvious if
    this ever runs against a template from before the real PLS
    column existed, too.
    """

    import shutil

    scratch = Path(tmp_path) / "scratch_template.xlsx"
    shutil.copy2(REAL_TEMPLATE, scratch)

    workbook = load_workbook(scratch)

    for worksheet in workbook.worksheets:
        CompanyReport.insert_technology_column(
            worksheet, after_header="Speed Mentoring",
            new_header="Synthetic Fixture Column",
        )

    workbook.save(scratch)

    reloaded = load_workbook(scratch)

    for worksheet in reloaded.worksheets:
        column_map = CompanyReport.get_column_mapping(worksheet)
        assert "synthetic fixture column" in column_map, worksheet.title
        assert "speed mentoring" in column_map, worksheet.title
        assert (
            column_map["synthetic fixture column"]
            == column_map["speed mentoring"] + 1
        ), worksheet.title

    reloaded.close()
