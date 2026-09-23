"""
=========================================================
Learning Report Automation

Module:
    lr/deep_mentoring/roster.py

Purpose:
    Reads the Deep Mentoring roster workbook into a flat list
    of participant rows - one per person, across the 7
    technology sheets (AI, BDA, BLC, CC, CS, IOT, RPA). Every
    row belongs to exactly one group; the roster has no
    duplicate emails across sheets (verified in Phase 0: 271
    rows, 271 distinct emails).

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import re

import openpyxl

from lr.deep_mentoring.constants import (
    ROSTER_EMAIL_COLUMN,
    ROSTER_GROUP_COLUMN,
    ROSTER_NAME_COLUMN,
    ROSTER_ORGANIZATION_COLUMN,
    ROSTER_REFERENCE_SESSION_1_COLUMN,
    ROSTER_SHEETS,
)

_TRAILING_PARENTHETICAL = re.compile(r"\s*\([^()]*\)\s*$")


def normalize_email(value) -> str:
    """Trims and lowercases; None/NaN becomes "" rather than "none"."""

    if value is None:
        return ""

    text = str(value).strip()

    if not text or text.lower() == "nan":
        return ""

    return text.lower()


def normalize_group_code(value) -> str:
    """Strips stray whitespace only - group codes like
    "DM-RPA-01 (B1B2I2) " keep their bracketed level, just
    without the trailing space some rows have."""

    if value is None:
        return ""

    return str(value).strip()


def strip_trailing_parenthetical(name) -> str:
    """"Shirisha Nampalli (BR)" -> "Shirisha Nampalli". Only
    strips a parenthetical anchored at the end of the string, so
    a name that happens to contain "(...)" mid-string is left
    alone."""

    if name is None:
        return ""

    return _TRAILING_PARENTHETICAL.sub("", str(name)).strip()


def normalized_token_set(name) -> frozenset:
    """Case/order-insensitive comparison key for auto-matching by
    name - "Shirisha Nampalli" and "Nampalli Shirisha" produce the
    same set."""

    return frozenset(str(name).strip().lower().split())


def load_roster(workbook_path) -> list[dict]:
    """
    Returns one dict per roster row:

        technology, name, email (normalized), group
        (normalized), reference_session_1 (True/False/None -
        only ever True/False on the AI sheet; None everywhere
        else, since no other sheet has that column).
    """

    workbook = openpyxl.load_workbook(
        workbook_path, read_only=True, data_only=True
    )

    rows = []

    for sheet_name in ROSTER_SHEETS:

        worksheet = workbook[sheet_name]

        sheet_rows = list(worksheet.iter_rows(values_only=True))

        header = sheet_rows[0]

        name_index = header.index(ROSTER_NAME_COLUMN)
        email_index = header.index(ROSTER_EMAIL_COLUMN)
        group_index = header.index(ROSTER_GROUP_COLUMN)
        organization_index = header.index(ROSTER_ORGANIZATION_COLUMN)

        reference_index = (
            header.index(ROSTER_REFERENCE_SESSION_1_COLUMN)
            if ROSTER_REFERENCE_SESSION_1_COLUMN in header
            else None
        )

        for raw_row in sheet_rows[1:]:

            if raw_row[name_index] is None and raw_row[email_index] is None:
                continue

            reference_session_1 = None
            reference_session_1_filled = False

            if reference_index is not None:

                raw_reference = raw_row[reference_index]

                # Distinct from reference_session_1 itself: a blank
                # cell and a cell hand-marked "not present" both
                # resolve reference_session_1 to False, but only
                # the latter should count as the group actually
                # having a hand-tally to cross-check against (see
                # cli.py's _reference_diff_warnings).
                reference_session_1_filled = raw_reference is not None

                reference_session_1 = (
                    str(raw_reference).strip().lower() == "p"
                    if raw_reference is not None
                    else False
                )

            organization = raw_row[organization_index]

            rows.append({
                "technology": sheet_name,
                "name": str(raw_row[name_index]).strip(),
                "email": normalize_email(raw_row[email_index]),
                "group": normalize_group_code(raw_row[group_index]),
                "organization": str(organization).strip() if organization else "",
                "reference_session_1": reference_session_1,
                "reference_session_1_filled": reference_session_1_filled,
            })

    workbook.close()

    return rows
