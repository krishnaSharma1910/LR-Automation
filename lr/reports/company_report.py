"""
=========================================================
Learning Report Automation

Module:
    company_report.py

Purpose:
    Updates an individual company worksheet inside the
    learning report workbook.

Version:
    v2.0.0

Author:
    Krishna Sharma
=========================================================
"""

from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from config.technologies import TECHNOLOGY_COLUMN_ALIASES
from config.rules import ATTENDANCE_RULES
from lr.exporters.excel_styles import CORRECTED_FILL, REVIEW_FILL


def normalize_text(value) -> str:
    """
    Normalizes text for case/whitespace-insensitive
    comparisons (e.g. worksheet header lookups).
    """

    return str(value).strip().lower()


# Columns that hold structural/identity data rather than
# technology attendance values. Everything else in the
# header row is treated as a technology column.
_STRUCTURAL_HEADERS = {
    normalize_text(header)
    for header in [
        "sno",
        "full name",
        "email id",
        "organization name",
        "program phase",
        "total minutes",
        "total hours",
    ]
}

_GRAND_TOTAL_LABEL = normalize_text("Grand Total")


class CompanyReport:
    """
    Handles updating a single company worksheet.
    """

    @staticmethod
    def get_column_mapping(
        worksheet: Worksheet
    ) -> dict:
        """
        Reads the header row and returns a mapping
        of column names to Excel column numbers.
        """

        column_map = {}

        for cell in worksheet[1]:

            if cell.value is None:
                continue

            column_map[normalize_text(cell.value)] = cell.column

        return column_map

    @staticmethod
    def get_participant_rows(
        worksheet: Worksheet,
        column_map: dict
    ) -> dict:
        """
        Builds a lookup of participant email
        to worksheet row number.
        """

        email_column = column_map[normalize_text("Email ID")]

        participant_rows = {}

        for row in range(2, worksheet.max_row + 1):

            email = worksheet.cell(
                row=row,
                column=email_column
            ).value

            if email is None:
                continue

            email = str(email).strip().lower()

            # Skip anything that isn't an email
            if "@" not in email:
                continue

            participant_rows[email] = row

        return participant_rows

    @staticmethod
    def build_attendance_lookup(final_attendance_df) -> dict:
        """
        Creates a lookup of registered participant email
        to attendance minutes.
        """

        lookup = {}

        for _, row in final_attendance_df.iterrows():

            lookup[
                row["email"].strip().lower()
            ] = row["attendance_minutes"]

        return lookup


    @staticmethod
    def build_review_lookup(review_candidates_df) -> set:
        """
        Returns registered participant emails that are the
        best candidate match for an unresolved attendee (from
        name/email-username similarity), so their row can be
        flagged "Review" pending manual confirmation.

        Only the top (highest-confidence) candidate per
        unresolved attendee is used - review_candidates_df
        lists candidates in descending confidence order per
        attendee.
        """

        if review_candidates_df.empty:
            return set()

        top_candidates = review_candidates_df.drop_duplicates(
            subset="zoom_email",
            keep="first"
        )

        return {
            email.strip().lower()
            for email in top_candidates["candidate_email"]
        }


    @staticmethod
    def build_ignored_lookup(ignored_df) -> set:
        """
        Returns ignored participant emails.
        """

        return {
            email.strip().lower()
            for email in ignored_df["email"]
        }

    @staticmethod
    def build_corrected_lookup(suggestions_df) -> set:
        """
        Returns registered participant emails whose
        attendance was filled in by automatic email
        reconciliation this run (e.g. a typo'd Zoom email
        matched to a registered participant by username)
        rather than a direct email match, so the
        corresponding cell can be highlighted for manual
        verification.
        """

        if suggestions_df.empty:
            return set()

        return {
            email.strip().lower()
            for email in suggestions_df["registered_email"]
        }

    @staticmethod
    def apply_cap(value, max_minutes):
        """
        Applies a per-technology attendance cap to a raw
        minutes value. Shared, single-source-of-truth version
        of the "reported vs raw" distinction (see
        AttendanceRecord.raw_minutes in lr/db/models.py) - used
        both by resolve_attendance() below (Excel/DB writes) and
        by the API's attendance responses (lr/api), so there's
        one place that knows how a cap gets applied, not two.
        """

        if max_minutes is None or not isinstance(value, (int, float)):
            return value

        return min(value, max_minutes)

    @staticmethod
    def resolve_attendance(
        email: str,
        attendance_lookup: dict,
        review_lookup: set,
        ignored_lookup: set,
        max_minutes=None
    ):
        """
        Decides one participant's cell value/status from the
        three lookups, using the same priority written to
        Excel: Ignored > Review-candidate > matched/absent.

        Pulled out of update_attendance() as its own function
        so the database write-path can make the identical
        decision without a second, separately-maintained copy
        of this logic that could quietly drift from what's
        actually written to the report.

        attendance_lookup holds the RAW (deduplicated but
        uncapped) minutes - the per-technology attendance cap
        is applied here, at the point a value is actually
        decided, rather than earlier in the pipeline. This is
        deliberate: capping early would permanently destroy the
        true observed duration before it's ever recorded
        anywhere. Callers that need the report-facing (capped)
        number pass max_minutes; the database write-path omits
        it to get the true raw value for AttendanceRecord.raw_minutes.

        Returns (value, is_review) - value is an int, or the
        literal string "Ignored"/"Review".
        """

        value = attendance_lookup.get(email, 0)

        if email in ignored_lookup:
            return "Ignored", False

        # "Review" marks a candidate match for an unresolved
        # attendee, not necessarily this person's own
        # attendance - it must never overwrite a value this
        # person already has confirmed under their own email.
        is_review = value == 0 and email in review_lookup

        if is_review:
            return "Review", True

        return CompanyReport.apply_cap(value, max_minutes), False

    @staticmethod
    def find_technology_column(column_map: dict, technology: str) -> int | None:
        """
        Looks up a technology's column, falling back to any
        known historical rename (e.g. an older template still
        says "Role Model" where a newer one says "PLS") before
        giving up. Shared by update_attendance() and the
        reconciliation "approve" single-cell patch
        (lr/exporters/learning_report.py's patch_participant_cell)
        so the alias fallback only lives in one place.
        """

        technology_key = normalize_text(technology)

        if technology_key in column_map:
            return column_map[technology_key]

        for alias in TECHNOLOGY_COLUMN_ALIASES.get(technology, []):

            alias_key = normalize_text(alias)

            if alias_key in column_map:
                return column_map[alias_key]

        return None

    @staticmethod
    def update_attendance(
        worksheet: Worksheet,
        attendance_lookup: dict,
        review_lookup: set,
        ignored_lookup: set,
        corrected_lookup: set,
        technology: str
    ):
        """
        Updates one company worksheet
        with attendance information.
        """

        column_map = CompanyReport.get_column_mapping(
            worksheet
        )

        participant_rows = CompanyReport.get_participant_rows(
            worksheet,
            column_map
        )

        technology_column = CompanyReport.find_technology_column(
            column_map, technology
        )

        if technology_column is None:

            raise ValueError(
                f"No '{technology}' column found on worksheet "
                f"'{worksheet.title}'."
            )

        # attendance_lookup holds raw (uncapped) minutes - the
        # report-facing value is capped here, at write time, so
        # the raw duration stays available upstream (e.g. for
        # AttendanceRecord.raw_minutes) instead of being
        # destroyed the moment a rule is applied.
        max_minutes = ATTENDANCE_RULES.get(technology, {}).get("max_minutes")

        for email, row_number in participant_rows.items():

            value, is_review = CompanyReport.resolve_attendance(
                email, attendance_lookup, review_lookup, ignored_lookup,
                max_minutes
            )

            cell = worksheet.cell(
                row=row_number,
                column=technology_column
            )

            cell.value = value

            if email in corrected_lookup:
                cell.fill = CORRECTED_FILL
            elif is_review:
                cell.fill = REVIEW_FILL

    @staticmethod
    def get_technology_columns(worksheet: Worksheet) -> list:
        """
        Returns the worksheet column numbers that hold
        technology attendance values, i.e. every header
        that isn't structural (name, email, totals, etc).

        Reads the header row directly rather than via
        get_column_mapping()'s dict, because a dict keyed
        by header text collapses duplicate headers (e.g.
        HAVISOLUTIONS has two "Role Model" columns) down
        to one column — silently dropping the other from
        any totals.
        """

        columns = []

        for cell in worksheet[1]:

            if cell.value is None:
                continue

            if normalize_text(cell.value) in _STRUCTURAL_HEADERS:
                continue

            columns.append(cell.column)

        return columns

    @staticmethod
    def find_grand_total_row(worksheet: Worksheet):
        """
        Locates the Grand Total row by its label in
        column A. Row position varies per worksheet, so
        this searches rather than assumes a fixed offset.
        """

        for row in range(2, worksheet.max_row + 1):

            label = worksheet.cell(row=row, column=1).value

            if label and normalize_text(label) == _GRAND_TOTAL_LABEL:
                return row

        return None

    @staticmethod
    def calculate_totals(worksheet: Worksheet) -> None:
        """
        Writes per-participant Total Minutes / Total hours
        formulas and populates the Grand Total row.

        Uses native Excel SUM formulas rather than computing
        values in Python: SUM() ignores the "Ignored" / "Review"
        text values that update_attendance() writes into
        technology cells, so the exclusion rule doesn't need to
        be duplicated here, and totals stay live if the workbook
        is later edited by hand.
        """

        column_map = CompanyReport.get_column_mapping(
            worksheet
        )

        participant_rows = CompanyReport.get_participant_rows(
            worksheet,
            column_map
        )

        if not participant_rows:
            return

        technology_columns = CompanyReport.get_technology_columns(
            worksheet
        )

        if not technology_columns:
            return

        first_tech_letter = get_column_letter(min(technology_columns))
        last_tech_letter = get_column_letter(max(technology_columns))

        total_minutes_column = column_map[normalize_text("Total Minutes")]
        total_hours_column = column_map[normalize_text("Total hours")]

        total_minutes_letter = get_column_letter(total_minutes_column)

        for row_number in participant_rows.values():

            worksheet.cell(
                row=row_number,
                column=total_minutes_column
            ).value = (
                f"=SUM({first_tech_letter}{row_number}:"
                f"{last_tech_letter}{row_number})"
            )

            worksheet.cell(
                row=row_number,
                column=total_hours_column
            ).value = f"=ROUND({total_minutes_letter}{row_number}/60,0)"

        grand_total_row = CompanyReport.find_grand_total_row(worksheet)

        if grand_total_row is None:
            return

        first_row = min(participant_rows.values())
        last_row = max(participant_rows.values())

        for column in technology_columns:

            letter = get_column_letter(column)

            worksheet.cell(
                row=grand_total_row,
                column=column
            ).value = f"=SUM({letter}{first_row}:{letter}{last_row})"

        worksheet.cell(
            row=grand_total_row,
            column=total_minutes_column
        ).value = (
            f"=SUM({total_minutes_letter}{first_row}:"
            f"{total_minutes_letter}{last_row})"
        )

        worksheet.cell(
            row=grand_total_row,
            column=total_hours_column
        ).value = f"=ROUND({total_minutes_letter}{grand_total_row}/60,0)"

    @staticmethod
    def is_valid_company_sheet(
        worksheet: Worksheet
    ) -> bool:
        """
        Returns True if the worksheet
        contains the expected participant layout.
        """

        column_map = CompanyReport.get_column_mapping(
            worksheet
        )

        required_columns = [
            "Email ID",
            "Full Name"
        ]

        return all(
            normalize_text(column) in column_map
            for column in required_columns
        )