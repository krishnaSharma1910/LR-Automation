"""
=========================================================
Learning Report Automation

Module:
    lr/deep_mentoring/workbook.py

Purpose:
    Writes the Deep Mentoring attendance workbook - a
    Deep-Mentoring-only look built from scratch with openpyxl,
    never merged into lr/exporters/learning_report.py or
    snapshot_report.py (those are the monthly Learning Report's
    exporters and stay untouched by this program). Five kinds of
    sheets: Roster Links (every roster row and how it was linked
    to a participant, if at all - see roster_linker.py), Main
    (every roster participant), one per company, Review
    (unresolved roster-link questions and Zoom rows, with scored
    candidates), and Warnings.

    Every roster_row here is expected to already carry the
    linked_email/linked_name/linked_company_name/
    linked_worksheet_name/link_method/link_score fields
    cli.py's _enrich_roster_row() adds - this module only reads
    them, never resolves identity itself.

Version:
    v2.0.0

Author:
    Krishna Sharma
=========================================================
"""

import re

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from lr.exporters.excel_styles import REVIEW_FILL

HEADER_FILL = PatternFill(
    start_color="1F4E78", end_color="1F4E78", fill_type="solid"
)
HEADER_FONT = Font(color="FFFFFF", bold=True)

NOT_MATCHED_NOTE = "Not matched to a participant record"

_INVALID_SHEET_CHARS = re.compile(r"[\[\]:*?/\\]")


def _safe_sheet_name(name: str, taken: set) -> str:
    """
    Company sheets use companies.worksheet_name, which is
    already a valid, pre-picked <=31-char Excel name - this only
    exists as a defensive fallback (e.g. Review/Warnings, or a
    worksheet_name that collides with one already taken in this
    workbook) so a bad name can never crash the write.
    """

    cleaned = _INVALID_SHEET_CHARS.sub(" ", name).strip()[:31] or "Sheet"

    candidate = cleaned

    suffix = 2

    while candidate in taken:

        candidate = f"{cleaned[:28]}~{suffix}"

        suffix += 1

    taken.add(candidate)

    return candidate


def _write_header(worksheet, headers: list) -> None:

    for column_index, header in enumerate(headers, start=1):

        cell = worksheet.cell(row=1, column=column_index, value=header)

        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center")

    worksheet.freeze_panes = "A2"


def _autosize(worksheet, headers: list) -> None:

    for column_index, header in enumerate(headers, start=1):

        letter = get_column_letter(column_index)

        width = max(12, min(40, len(str(header)) + 4))

        worksheet.column_dimensions[letter].width = width


def _roster_headers(session_numbers: list) -> list:

    return (
        ["Name", "Email", "Company", "Technology", "Group"]
        + [f"Session {n}" for n in session_numbers]
        + ["Sessions Present", "Note"]
    )


def _write_roster_sheet(
    worksheet,
    rows: list,
    session_numbers: list,
    attendance: dict,
    processed_sessions_by_group: dict,
) -> None:

    headers = _roster_headers(session_numbers)

    _write_header(worksheet, headers)

    row_number = 2

    for roster_row in rows:

        company_name = roster_row["linked_company_name"] or ""

        note = "" if roster_row["link_method"] != "unlinked" else NOT_MATCHED_NOTE

        group = roster_row["group"]

        cells = [
            roster_row["name"], roster_row["email"], company_name,
            roster_row["technology"], group,
        ]

        present_count = 0

        for session_number in session_numbers:

            if session_number not in processed_sessions_by_group.get(group, set()):

                cells.append(None)
                continue

            present_minutes = attendance.get((group, session_number), {})

            if roster_row["email"] in present_minutes:

                cells.append("Present")
                present_count += 1

            else:

                cells.append("Absent")

        cells.append(present_count)
        cells.append(note)

        for column_index, value in enumerate(cells, start=1):

            cell = worksheet.cell(row=row_number, column=column_index, value=value)

            if note and column_index == len(headers):
                cell.fill = REVIEW_FILL

        row_number += 1

    _autosize(worksheet, headers)


def _write_review_sheet(worksheet, review_rows: list) -> None:
    """
    Two kinds of rows share this sheet, distinguished by "Kind":
    "Roster Link" (from roster_linker.py, before any Zoom file is
    touched - answered via roster_overrides.csv) and "Zoom
    Attendee" (from matcher.py - answered via resolutions.csv). A
    roster-link row has no session/minutes of its own (linking
    isn't session-specific), so those columns are blank for it.
    """

    headers = [
        "Kind", "Group", "Session", "Raw Name", "Raw Email", "Minutes",
        "Candidate 1", "Candidate 1 Email", "Candidate 1 Score",
        "Candidate 2", "Candidate 2 Email", "Candidate 2 Score",
        "Candidate 3", "Candidate 3 Email", "Candidate 3 Score",
        "Reason",
    ]

    _write_header(worksheet, headers)

    row_number = 2

    kind_labels = {"roster_link": "Roster Link", "zoom_attendee": "Zoom Attendee"}

    for review_row in review_rows:

        candidates = review_row.get("candidates", [])

        cells = [
            kind_labels.get(review_row.get("kind"), review_row.get("kind")),
            review_row["group"], review_row["session"],
            review_row["raw_name"], review_row["raw_email"],
            review_row["minutes"],
        ]

        for slot in range(3):

            if slot < len(candidates):

                candidate = candidates[slot]

                cells += [
                    candidate["candidate_name"],
                    candidate["candidate_email"],
                    candidate["score"],
                ]

            else:

                cells += [None, None, None]

        cells.append(review_row.get("reason", ""))

        for column_index, value in enumerate(cells, start=1):

            cell = worksheet.cell(row=row_number, column=column_index, value=value)
            cell.fill = REVIEW_FILL

        row_number += 1

    _autosize(worksheet, headers)


def _write_roster_links_sheet(worksheet, roster_rows: list) -> None:
    """
    Note carries forward what automatic linking had flagged when a
    manual_override resolved a review row (e.g. an exact-email
    match whose name looked unrelated) - see roster_linker.py's
    RosterLink.note. Keeps that discrepancy visible on this sheet
    rather than letting it disappear the moment it's confirmed.
    """

    headers = [
        "Name", "Roster Email", "Group", "Technology",
        "Linked Participant Name", "Linked Participant Email",
        "Linked Company", "Link Method", "Score", "Note",
    ]

    _write_header(worksheet, headers)

    for row_number, roster_row in enumerate(roster_rows, start=2):

        cells = [
            roster_row["name"], roster_row["email"], roster_row["group"],
            roster_row["technology"], roster_row["linked_name"],
            roster_row["linked_email"], roster_row["linked_company_name"],
            roster_row["link_method"], roster_row["link_score"],
            roster_row.get("link_note") or "",
        ]

        for column_index, value in enumerate(cells, start=1):

            cell = worksheet.cell(row=row_number, column=column_index, value=value)

            if roster_row["link_method"] == "unlinked" or roster_row.get("link_note"):
                cell.fill = REVIEW_FILL

    _autosize(worksheet, headers)


def _write_warnings_sheet(worksheet, warning_rows: list) -> None:

    headers = ["Type", "Group", "Detail"]

    _write_header(worksheet, headers)

    for row_number, warning in enumerate(warning_rows, start=2):

        worksheet.cell(row=row_number, column=1, value=warning.get("type"))
        worksheet.cell(row=row_number, column=2, value=warning.get("group"))
        worksheet.cell(row=row_number, column=3, value=warning.get("detail"))

    _autosize(worksheet, headers)


def build_workbook(
    roster_rows: list,
    session_numbers: list,
    attendance: dict,
    processed_sessions_by_group: dict,
    review_rows: list,
    warning_rows: list,
    output_path,
) -> None:
    """
    roster_rows: enriched by cli.py's _enrich_roster_row() - each
    one already carries its link result (see this module's
    docstring), so this function never resolves identity itself.

    attendance: {(group, session_number): {roster_email: minutes}}
    - one entry per (group, session) actually processed.

    processed_sessions_by_group: {group: {session_number, ...}}
    - which columns are real for that group vs. blank
    ("hasn't happened yet").
    """

    workbook = Workbook()

    roster_links_sheet = workbook.active
    roster_links_sheet.title = "Roster Links"

    _write_roster_links_sheet(roster_links_sheet, roster_rows)

    taken_sheet_names = {"Roster Links"}

    main_sheet = workbook.create_sheet(
        _safe_sheet_name("Main", taken_sheet_names)
    )

    _write_roster_sheet(
        main_sheet, roster_rows, session_numbers, attendance,
        processed_sessions_by_group,
    )

    linked_rows_by_worksheet: dict = {}

    for roster_row in roster_rows:

        if roster_row["link_method"] == "unlinked":
            continue

        linked_rows_by_worksheet.setdefault(
            roster_row["linked_worksheet_name"], []
        ).append(roster_row)

    for worksheet_name in sorted(linked_rows_by_worksheet):

        sheet_name = _safe_sheet_name(worksheet_name, taken_sheet_names)

        company_sheet = workbook.create_sheet(sheet_name)

        _write_roster_sheet(
            company_sheet, linked_rows_by_worksheet[worksheet_name],
            session_numbers, attendance, processed_sessions_by_group,
        )

    review_sheet = workbook.create_sheet(
        _safe_sheet_name("Review", taken_sheet_names)
    )
    _write_review_sheet(review_sheet, review_rows)

    warnings_sheet = workbook.create_sheet(
        _safe_sheet_name("Warnings", taken_sheet_names)
    )
    _write_warnings_sheet(warnings_sheet, warning_rows)

    output_path.parent.mkdir(parents=True, exist_ok=True)

    workbook.save(output_path)
