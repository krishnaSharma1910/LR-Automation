"""
=========================================================
Learning Report Automation

Module:
    test_slim_template_merge_shift.py

Purpose:
    Regression test for slim_template()'s side of the same
    stray-merge bug tests/test_roster_merge_shift.py covers on the
    write_roster_rows() (insert_rows) side. slim_template() removes
    a raw template's baked-in participant rows via delete_rows() -
    a merge below that deleted block (the real template's
    disclaimer row) used to be left behind at its OLD absolute row
    rather than moving up with it, for exactly the same reason
    insert_rows() left one behind: openpyxl shifts cell VALUES on
    delete_rows()/insert_rows(), never merge-range DEFINITIONS.

    tests/fixtures/roster_merge_shift_raw_template.xlsx models an
    "unslimmed" sheet: a header-row merge (must stay put - it's
    above anything being deleted), five baked-in participant rows
    (four of which get deleted), a merge INSIDE that block (a
    per-row note - must be gone afterward, not left dangling at a
    row number new content later occupies), Grand Total, and two
    merges below it (disclaimer/"prepared by" stand-ins - must
    shift up by exactly the deleted row count).

Usage:
    pytest tests/test_slim_template_merge_shift.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from config.settings import MASTER_DIR
from lr.exporters import snapshot_report

FIXTURE = Path(__file__).parent / "fixtures" / "roster_merge_shift_raw_template.xlsx"
REAL_TEMPLATE = MASTER_DIR / "Company_Layout_Template.xlsx"


def _merge_span(worksheet, row):
    return next(
        (
            (r.min_col, r.max_col)
            for r in worksheet.merged_cells.ranges
            if r.min_row == row and r.max_row == row
        ),
        None,
    )


def test_slim_template_shifts_merges_below_the_deleted_block(tmp_path):
    """
    Four rows get deleted (rows 3-6, since Grand Total starts at raw
    row 7 and _SCAFFOLD_ROW is 2). Checks all three classes at once:
    a merge above the deletion (untouched), a merge inside it (gone),
    and merges below it (shifted up by exactly 4 - the deleted count).
    """

    dest = tmp_path / "slimmed.xlsx"
    snapshot_report.slim_template(FIXTURE, dest)
    worksheet = load_workbook(dest)["SyntheticCo"]

    # Above the deletion: the header row's own merge is completely
    # untouched - still at row 1, not shifted at all.
    assert _merge_span(worksheet, 1) == (6, 7)
    assert worksheet.cell(row=1, column=6).value == "Totals"

    # Grand Total shifted from raw row 7 up to row 3 (shift = -4).
    assert worksheet.cell(row=3, column=1).value == "Grand Total"
    assert _merge_span(worksheet, 3) == (1, 2)

    # The two merges below Grand Total shifted by the SAME amount -
    # not left behind at their raw rows (8 and 9).
    assert _merge_span(worksheet, 4) == (3, 7)
    assert worksheet.cell(row=4, column=3).value == (
        "Disclaimer: figures pending final review."
    )
    assert _merge_span(worksheet, 5) == (1, 2)
    assert worksheet.cell(row=5, column=1).value == (
        "Prepared by Learning Report Automation"
    )

    # The merge INSIDE the deleted block (raw row 4's per-row note,
    # E4:F4) is gone - not re-merged anywhere, including at the new
    # row 4 the disclaimer now occupies (which would otherwise hide
    # the disclaimer's own text under it - the same class of bug
    # this whole fix is for, just via delete_rows() instead of
    # insert_rows()).
    assert _merge_span(worksheet, 4) != (5, 6)
    all_spans = {
        (r.min_row, r.min_col, r.max_col) for r in worksheet.merged_cells.ranges
    }
    assert (4, 5, 6) not in all_spans

    # Exactly the four expected merges survive - nothing extra.
    assert len(list(worksheet.merged_cells.ranges)) == 4


def _build_straddling_fixture():
    """
    An in-memory sheet with a merge that starts INSIDE the block
    slim_template() is about to delete and ends AFTER it (rows 3-4,
    where rows 2-3 are deleted and Grand Total is row 4) - not a
    checked-in fixture, since this shape doesn't exist anywhere in
    the real template (see the test below) and only needs to exist
    for this one defensive check.
    """

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "SyntheticCo"

    headers = ["Sno", "Full Name", "Email ID", "Organization Name", "Program Phase"]
    for col, header in enumerate(headers, start=1):
        worksheet.cell(row=1, column=col, value=header)

    worksheet.cell(row=2, column=2, value="Baked Participant 1")
    worksheet.cell(row=3, column=2, value="Baked Participant 2")
    worksheet.cell(row=4, column=1, value="Grand Total")

    # Straddles the boundary: starts at row 3 (inside [3, 4) - the
    # block about to be deleted) and ends at row 4 (Grand Total's
    # own row, which survives).
    worksheet.cell(row=3, column=4, value="straddling note")
    worksheet.merge_cells(start_row=3, start_column=4, end_row=4, end_column=4)

    return workbook


@pytest.mark.skipif(
    not REAL_TEMPLATE.exists(), reason="real master template not available locally"
)
def test_the_real_template_has_no_row_spanning_merge_to_straddle_a_deletion(
    tmp_path,
):
    """
    slim_template()'s fix only ever looks at a captured span's
    starting row when deciding whether it survived the deletion
    (see snapshot_report.py) - a merge that starts inside the
    deleted block and ends below it (in Grand Total's row or
    beyond) would be dropped whole, silently losing the surviving
    half's formatting, rather than being correctly clipped to just
    that half.

    This can't happen against the real template: every merge in it
    is a single ROW widened across several columns (a label like
    "Grand Total" or a disclaimer needing more horizontal room) -
    never a merge spanning multiple ROWS, which would mean two
    different participants sharing one cell. Confirmed directly
    against every sheet, not assumed.
    """

    workbook = load_workbook(REAL_TEMPLATE)

    row_spanning = [
        (worksheet.title, str(merged_range))
        for worksheet in workbook.worksheets
        for merged_range in worksheet.merged_cells.ranges
        if merged_range.min_row != merged_range.max_row
    ]

    assert row_spanning == []


def test_a_straddling_merge_is_dropped_cleanly_not_left_dangling(tmp_path):
    """
    Documents the defined (if imperfect) behavior for the
    hypothetical case the test above shows doesn't occur today: a
    merge starting inside the deleted block is dropped in full
    (losing the surviving half's box, rather than corrupting
    anything) - not left as a dangling reference that could
    overlap whatever new content ends up at its old row number.
    """

    dest = tmp_path / "straddling.xlsx"
    _build_straddling_fixture().save(dest)

    output = tmp_path / "straddling_slimmed.xlsx"
    snapshot_report.slim_template(dest, output)

    worksheet = load_workbook(output)["SyntheticCo"]

    # Deleted rows 2 (one row: from _SCAFFOLD_ROW+1=2 to
    # grand_total_row-1=3... wait, _SCAFFOLD_ROW is row 2 here per
    # the module constant, so row 2 IS the scaffold and row 3 is
    # the only row deleted). Grand Total ends up at row 3.
    assert worksheet.cell(row=3, column=1).value == "Grand Total"

    # The straddling merge is gone entirely - no dangling reference
    # left anywhere, and nothing else was corrupted by its removal.
    assert list(worksheet.merged_cells.ranges) == []
