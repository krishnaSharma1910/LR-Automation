"""
=========================================================
Learning Report Automation

Module:
    session_columns.py

Purpose:
    A technology can run more than once in a reporting month
    (November 2026: Cyber Security on the 12th and the 27th).
    Each session is stored as its own AttendanceRecord, told apart
    by session_date, and gets its own report column.

    Naming: a technology with one session in a cycle keeps its
    plain column ("Cyber Security"), exactly as before. With two
    or more, every session is numbered in date order -
    "Cyber Security 1", "Cyber Security 2" - so uploading the
    27th before the 12th still ends with the 12th as session 1.
    A null session_date (LMS, or a record written before
    sessions existed) sorts first.

    Because numbering depends on every session in the cycle, a
    multi-session technology's columns are always rebuilt from
    the stored records (write_technology_sessions()), never
    patched one file at a time.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from copy import copy
from datetime import date

from openpyxl.worksheet.worksheet import Worksheet
from sqlalchemy import select
from sqlalchemy.orm import Session

from lr.db.models import AttendanceRecord, Participant, Technology
from lr.exporters.excel_styles import CORRECTED_FILL, REVIEW_FILL
from lr.reports.company_report import (
    CompanyReport,
    base_technology_header,
    normalize_text,
)


def session_header(technology_name: str, number: int) -> str:
    return f"{technology_name.strip()} {number}"


def _sort_key(session_date: date | None):
    return (session_date is not None, session_date or date.min)


def session_dates(
    db: Session, reporting_cycle_id: int, technology_id: int
) -> list[date | None]:
    """Every distinct session of this technology in this cycle, in
    report order."""

    dates = db.execute(
        select(AttendanceRecord.session_date)
        .where(
            AttendanceRecord.reporting_cycle_id == reporting_cycle_id,
            AttendanceRecord.technology_id == technology_id,
        )
        .distinct()
    ).scalars().all()

    return sorted(dates, key=_sort_key)


def session_labels(
    db: Session, reporting_cycle_id: int, technology: Technology
) -> dict:
    """session_date -> report column header for this technology in
    this cycle. One entry, the plain technology name, when it ran
    once; numbered headers when it ran more than once."""

    dates = session_dates(db, reporting_cycle_id, technology.id)

    if len(dates) <= 1:
        return {session_date: technology.name for session_date in dates} or {
            None: technology.name
        }

    return {
        session_date: session_header(technology.name, number)
        for number, session_date in enumerate(dates, start=1)
    }


def label_for(
    db: Session, reporting_cycle_id: int, technology: Technology, session_date
) -> str:
    return session_labels(db, reporting_cycle_id, technology).get(
        session_date, technology.name
    )


class SessionLabelCache:
    """
    session_label for API rows - "Cyber Security 2" when that
    technology ran more than once in the row's cycle, None when it
    ran once (the plain technology_name already says it). Caches
    per (cycle, technology), so a page of rows costs one query per
    pair, not one per row.
    """

    def __init__(self, db: Session):
        self._db = db
        self._labels = {}

    def __call__(self, reporting_cycle_id: int, technology: Technology, session_date):

        key = (reporting_cycle_id, technology.id)

        if key not in self._labels:
            self._labels[key] = session_labels(self._db, reporting_cycle_id, technology)

        labels = self._labels[key]

        return labels.get(session_date) if len(labels) > 1 else None


def _technology_columns(worksheet: Worksheet, technology_name: str) -> list[int]:
    """Columns holding this technology - its plain header or any
    numbered session header - left to right."""

    target = normalize_text(technology_name)

    return [
        column
        for column in CompanyReport.get_technology_columns(worksheet)
        if normalize_text(
            base_technology_header(worksheet.cell(row=1, column=column).value)
        ) == target
    ]


def ensure_session_columns(
    worksheet: Worksheet, technology_name: str, headers: list[str]
) -> dict[str, int]:
    """
    Makes the sheet hold exactly `headers` (in order) for this
    technology, adjacent, where its column already is. Existing
    columns are relabelled in place and blanked (their values are
    rewritten by the caller from the database); missing ones are
    inserted after the last, styled like it. Returns header ->
    column.

    A sheet with no column for this technology at all (it was
    trimmed, or the template never had it) is left alone and
    returns {} - same as update_attendance(), which needs the
    column to exist.
    """

    columns = _technology_columns(worksheet, technology_name)

    if not columns:
        return {}

    while len(columns) < len(headers):
        last_header = worksheet.cell(row=1, column=columns[-1]).value
        CompanyReport.insert_technology_column(
            worksheet, after_header=last_header, new_header=headers[len(columns)]
        )
        columns = _technology_columns(worksheet, technology_name)

    column_map = CompanyReport.get_column_mapping(worksheet)
    participant_rows = CompanyReport.get_participant_rows(worksheet, column_map)
    email_column = column_map[normalize_text("Email ID")]

    mapping = {}

    for header, column in zip(headers, columns):

        worksheet.cell(row=1, column=column, value=header)

        # A relabelled column can carry a Review/Corrected fill that
        # belonged to a different session; reset each cell to the
        # row's own fill (the Email ID cell's - plain or banded).
        for row_number in participant_rows.values():
            cell = worksheet.cell(row=row_number, column=column)
            cell.value = None
            cell.fill = copy(worksheet.cell(row=row_number, column=email_column).fill)

        mapping[normalize_text(header)] = column

    return mapping


def write_technology_sessions(
    workbook, db: Session, reporting_cycle_id: int, technology: Technology
) -> int:
    """
    Writes every session of `technology` in this cycle into its
    numbered columns on every company sheet, from the stored
    AttendanceRecords - the same value/fill rules regenerate_cycle()
    uses (Ignored/Review as text, otherwise capped minutes; corrected
    and review fills). Rows are matched by the email on the sheet,
    so it works for snapshot and pre-snapshot cycles alike. Returns
    the number of cells written.
    """

    labels = session_labels(db, reporting_cycle_id, technology)
    headers = list(labels.values())

    records = db.execute(
        select(AttendanceRecord, Participant.email)
        .join(Participant, AttendanceRecord.participant_id == Participant.id)
        .where(
            AttendanceRecord.reporting_cycle_id == reporting_cycle_id,
            AttendanceRecord.technology_id == technology.id,
        )
    ).all()

    by_email_and_header = {
        (email.strip().lower(), labels[record.session_date]): record
        for record, email in records
    }

    written = 0

    for sheet_name in workbook.sheetnames:

        worksheet = workbook[sheet_name]

        if not CompanyReport.is_valid_company_sheet(worksheet):
            continue

        columns = ensure_session_columns(worksheet, technology.name, headers)

        if not columns:
            continue

        participant_rows = CompanyReport.get_participant_rows(
            worksheet, CompanyReport.get_column_mapping(worksheet)
        )

        for email, row_number in participant_rows.items():
            for header in headers:

                record = by_email_and_header.get((email, header))
                cell = worksheet.cell(
                    row=row_number, column=columns[normalize_text(header)]
                )

                if record is None:
                    cell.value = 0
                    continue

                if record.status in ("Ignored", "Review"):
                    cell.value = record.status
                else:
                    cell.value = CompanyReport.apply_cap(
                        record.raw_minutes, technology.max_minutes
                    )

                if record.is_corrected:
                    cell.fill = CORRECTED_FILL
                elif record.status == "Review":
                    cell.fill = REVIEW_FILL

                written += 1

        CompanyReport.calculate_totals(worksheet)

    return written
