"""
=========================================================
Learning Report Automation

Module:
    test_roster_merge_shift.py

Purpose:
    Regression test for the merged-cells bug the 2026-09 cloud
    review flagged in lr/exporters/snapshot_report.py's
    write_roster_rows(): once enough participants are inserted to
    reach the row a merge below Grand Total used to occupy, that
    merge - never shifted, because insert_rows() only shifts cell
    VALUES, not merge-range DEFINITIONS - overlaps a real
    participant row and hides its non-anchor cell values.

    tests/test_snapshot_report.py already covers this for the
    Grand Total merge itself, against the real (gitignored)
    template. This file covers the general case - ANY merge at or
    below the insertion point, not just Grand Total's own - against
    a small synthetic template safe to commit, since the real one
    can't be.

    roster_merge_shift_template.xlsx (tests/fixtures/) has three
    merges: Grand Total's own (row 3, already handled pre-fix),
    a second one row below it (row 4, standing in for the real
    template's disclaimer row - this is the one the review
    reported), and a third two rows below it (row 5, proving the
    fix isn't special-cased to "exactly one row below" either).

Usage:
    pytest tests/test_roster_merge_shift.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from pathlib import Path

import pytest
from openpyxl import load_workbook

from lr.exporters import snapshot_report
from lr.reports.company_report import CompanyReport

FIXTURE = Path(__file__).parent / "fixtures" / "roster_merge_shift_template.xlsx"

GRAND_TOTAL_ROW = 3
DISCLAIMER_ROW = 4
DISCLAIMER_TEXT = "Disclaimer: figures pending final review."
THIRD_ROW = 5
THIRD_TEXT = "Prepared by Learning Report Automation"


class _FakeParticipant:
    def __init__(self, index):
        self.name = f"Participant {index}"
        self.email = f"participant{index}@synthetic-seed.example"
        self.company_name = "SyntheticCo"
        self.program_phase = "Phase 2"


def _merge_span(worksheet, row):
    """(min_col, max_col) of the single-row merge starting at `row`,
    or None if there isn't one."""

    return next(
        (
            (r.min_col, r.max_col)
            for r in worksheet.merged_cells.ranges
            if r.min_row == row and r.max_row == row
        ),
        None,
    )


def _load_fresh_worksheet(tmp_path, name="synthetic.xlsx"):
    dest = tmp_path / name
    dest.write_bytes(FIXTURE.read_bytes())
    return load_workbook(dest)["SyntheticCo"], dest


@pytest.mark.parametrize("participant_count", range(0, 13))
def test_merges_below_grand_total_shift_with_inserted_rows(
    participant_count, tmp_path
):
    """
    For 0 through 12 participants: no merge ends up overlapping a
    participant row, every written value (roster + the two merges
    below Grand Total) survives a save/reload round trip, and both
    extra merges move down by exactly the number of rows inserted -
    not just Grand Total's own merge.
    """

    worksheet, dest = _load_fresh_worksheet(tmp_path)

    participants = [_FakeParticipant(i) for i in range(participant_count)]
    snapshot_report.write_roster_rows(worksheet, participants)

    worksheet.parent.save(dest)
    worksheet = load_workbook(dest)["SyntheticCo"]

    extra_rows_needed = max(participant_count - 1, 0)

    expected_grand_total_row = GRAND_TOTAL_ROW + extra_rows_needed
    expected_disclaimer_row = DISCLAIMER_ROW + extra_rows_needed
    expected_third_row = THIRD_ROW + extra_rows_needed

    # Grand Total label + merge followed the shift (already covered
    # for the real template elsewhere - checked here too since this
    # fixture is what proves the OTHER two merges alongside it).
    assert worksheet.cell(row=expected_grand_total_row, column=1).value == (
        "Grand Total"
    )
    assert _merge_span(worksheet, expected_grand_total_row) == (1, 2)

    # The two merges below it moved by the SAME shift - not left
    # behind at their original rows.
    assert _merge_span(worksheet, expected_disclaimer_row) == (3, 7)
    assert _merge_span(worksheet, expected_third_row) == (1, 2)

    # Their text is still there, and still inside the merge (not
    # orphaned by an unmerge that never got redone).
    assert (
        worksheet.cell(row=expected_disclaimer_row, column=3).value
        == DISCLAIMER_TEXT
    )
    assert worksheet.cell(row=expected_third_row, column=1).value == THIRD_TEXT

    # No merge anywhere overlaps a real participant row - the actual
    # bug: a stray merge hiding a participant's name/email/etc.
    participant_rows = set(
        CompanyReport.get_participant_rows(
            worksheet, CompanyReport.get_column_mapping(worksheet)
        ).values()
    )

    for merged_range in worksheet.merged_cells.ranges:
        overlapping_rows = set(
            range(merged_range.min_row, merged_range.max_row + 1)
        ) & participant_rows
        assert not overlapping_rows, (
            f"Merge {merged_range} overlaps participant row(s) "
            f"{overlapping_rows} at participant_count={participant_count}"
        )

    # Every participant's written values survived the round trip.
    column_map = CompanyReport.get_column_mapping(worksheet)
    for index, participant in enumerate(participants):
        row = 2 + index
        assert worksheet.cell(row=row, column=column_map["full name"]).value == (
            participant.name
        )
        assert worksheet.cell(row=row, column=column_map["email id"]).value == (
            participant.email
        )
