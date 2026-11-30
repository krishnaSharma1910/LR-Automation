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

import re
from copy import copy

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


_SESSION_SUFFIX = re.compile(r"^(?P<base>.*\S)\s+(?P<number>\d+)$")


def base_technology_header(header) -> str:
    """
    'Cyber Security 2' -> 'Cyber Security'; any other header comes
    back unchanged. A technology that ran more than once in a month
    gets one numbered column per session (lr/reports/session_columns.py),
    and everything that decides by technology - keeping or dropping a
    column - has to see them as that one technology.
    """

    text = str(header or "").strip()
    match = _SESSION_SUFFIX.match(text)
    return match.group("base") if match else text


COHORT_HOURS_HEADER = "Total Cohort Hours"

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
        COHORT_HOURS_HEADER,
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

        # Zoom exports list people who registered but never joined,
        # with 0 minutes. There is nothing to review for them, and
        # flagging would turn a candidate's 0 into "Review".
        if "attendance_minutes" in top_candidates.columns:
            top_candidates = top_candidates[
                top_candidates["attendance_minutes"].fillna(0) > 0
            ]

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
        configured rename in TECHNOLOGY_COLUMN_ALIASES (currently
        empty - see config/technologies.py; PLS and Role Model
        were its only entry until 2026-10, each now has its own
        real column) before giving up. Shared by update_attendance()
        and the reconciliation "approve" single-cell patch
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
    def _unmerge_ranges_from_column(worksheet: Worksheet, boundary_col: int) -> list:
        """
        Column-axis counterpart of snapshot_report.py's
        _unmerge_ranges_from() (row axis) - same underlying
        openpyxl gap, the other direction: insert_cols()/
        delete_cols() do not shift merged-cell ranges, so a merge
        anchored at or after the column being inserted/deleted is
        left behind at its OLD column instead of moving with the
        data (the exact bug class behind the 2026-09-29
        ARCHITECTURE_CONTRACT.md entry, here for columns instead
        of rows - found while splitting PLS and Role Model into
        separate columns, 2026-10).

        Captures every merged range whose LEFT edge is at or after
        `boundary_col` - mirroring _unmerge_ranges_from()'s own
        "starting row" rule exactly, so a range that only partially
        overlaps the boundary (starts before it, ends at or after
        it) is deliberately NOT captured here; see
        test_a_column_merge_straddling_the_boundary_is_left_alone
        for why that scope is safe for every sheet in the real
        template today. Call BEFORE the column operation; pass the
        returned spans to _remerge_ranges_shifted_column()
        afterward.
        """

        spans = [
            (
                merged_range.min_row,
                merged_range.max_row,
                merged_range.min_col,
                merged_range.max_col,
            )
            for merged_range in list(worksheet.merged_cells.ranges)
            if merged_range.min_col >= boundary_col
        ]

        for min_row, max_row, min_col, max_col in spans:
            worksheet.unmerge_cells(
                start_row=min_row, start_column=min_col,
                end_row=max_row, end_column=max_col,
            )

        return spans

    @staticmethod
    def _remerge_ranges_shifted_column(
        worksheet: Worksheet, spans: list, shift: int
    ) -> None:
        """Companion to _unmerge_ranges_from_column() - re-merges
        every captured span with both edges shifted by `shift`
        columns (positive after an insert, negative after a
        delete). Every span passed here started at or after the
        operation's boundary column (see _unmerge_ranges_from_column),
        so shifting both edges uniformly is correct - never a span
        this module unmerged that only partially moved."""

        for min_row, max_row, min_col, max_col in spans:
            worksheet.merge_cells(
                start_row=min_row, start_column=min_col + shift,
                end_row=max_row, end_column=max_col + shift,
            )

    @staticmethod
    def _copy_column_style(worksheet: Worksheet, source_col: int, dest_col: int) -> None:
        """Row-axis counterpart of snapshot_report.py's
        _copy_row_style() - copies one column's per-cell style
        (every row, header included) onto another, plus the
        column's own width. Used when a column is inserted
        blank: openpyxl gives it default/no styling, which would
        otherwise look visibly different from its neighbors."""

        source_letter = get_column_letter(source_col)
        dest_letter = get_column_letter(dest_col)

        for row in range(1, worksheet.max_row + 1):

            source_cell = worksheet.cell(row=row, column=source_col)
            dest_cell = worksheet.cell(row=row, column=dest_col)

            dest_cell.font = copy(source_cell.font)
            dest_cell.fill = copy(source_cell.fill)
            dest_cell.border = copy(source_cell.border)
            dest_cell.alignment = copy(source_cell.alignment)
            dest_cell.number_format = source_cell.number_format

        if source_letter in worksheet.column_dimensions:
            worksheet.column_dimensions[dest_letter].width = (
                worksheet.column_dimensions[source_letter].width
            )

    @staticmethod
    def insert_technology_column(
        worksheet: Worksheet, after_header: str, new_header: str
    ) -> int:
        """
        Inserts a brand new technology column immediately after an
        existing one (e.g. a new "PLS" column right after "Role
        Model" - see ARCHITECTURE_CONTRACT.md's 2026-10 entry on
        why they're no longer the same column). Styled to match
        `after_header`'s column so it's visually indistinguishable
        from a column that was always there; Grand Total's SUM
        formulas are never written here - calculate_totals() always
        recomputes them fresh from whatever columns currently exist,
        so a stale formula in the template itself (if the workbook
        is opened directly, never through a generated report) is
        cosmetic, not functional.

        Raises ValueError if `after_header` isn't found - fail
        loudly rather than silently insert nowhere a caller didn't
        expect.
        """

        column_map = CompanyReport.get_column_mapping(worksheet)
        after_key = normalize_text(after_header)

        if after_key not in column_map:
            raise ValueError(
                f"Can't insert '{new_header}' after '{after_header}' - "
                f"no '{after_header}' column found on worksheet "
                f"'{worksheet.title}'."
            )

        after_col = column_map[after_key]
        insert_at = after_col + 1

        spans = CompanyReport._unmerge_ranges_from_column(worksheet, insert_at)

        worksheet.insert_cols(insert_at)

        CompanyReport._copy_column_style(worksheet, after_col, insert_at)
        worksheet.cell(row=1, column=insert_at, value=new_header)

        CompanyReport._remerge_ranges_shifted_column(worksheet, spans, shift=1)

        return insert_at

    @staticmethod
    def remove_technology_columns(worksheet: Worksheet, keep: set) -> int:
        """
        Deletes every technology column whose header isn't in
        `keep` (comparison is case/whitespace-insensitive, via
        normalize_text) - not blanked, removed outright, so a
        technology with no file this cycle doesn't show up as an
        always-empty column (see ARCHITECTURE_CONTRACT.md's 2026-10
        entry). Structural columns (name, email, totals, ...) are
        never candidates - get_technology_columns() already
        excludes them.

        Removing several columns at once is NOT just repeated
        single-column deletion with a uniform shift: a merge whose
        own anchor cell sits in a column being deleted (e.g. the
        real template's disclaimer merge, anchored under "LMS",
        spanning into "Total Minutes") would lose its value
        entirely if deleted along with that column, even though
        part of the merge survives - delete_cols() moves a
        surviving cell's VALUE correctly on its own, but has no way
        to know a deleted cell's value belonged to a merge that
        should live on at a new anchor. So every merge on the sheet
        is captured (value, style, span) and unmerged BEFORE any
        column is touched, all requested columns are deleted, and
        each captured merge is restored afterward at its correct
        new span - computed from how many deleted columns sat
        before its left edge and at-or-before its right edge - or
        as a single plain cell if the surviving span is only one
        column wide (e.g. exactly the disclaimer case above).

        calculate_totals() must be called again afterward by the
        caller - it reads the header row fresh, so it correctly
        stops summing a column that no longer exists.
        """

        keep_keys = {normalize_text(header) for header in keep}

        # A numbered session column ("Cyber Security 2") stays with
        # its technology.
        def kept(header) -> bool:
            return (
                normalize_text(header) in keep_keys
                or normalize_text(base_technology_header(header)) in keep_keys
            )

        to_delete = sorted(
            column
            for column in CompanyReport.get_technology_columns(worksheet)
            if not kept(worksheet.cell(row=1, column=column).value)
        )

        if not to_delete:
            return 0

        captured = [
            (
                merged_range.min_row, merged_range.max_row,
                merged_range.min_col, merged_range.max_col,
            )
            for merged_range in list(worksheet.merged_cells.ranges)
        ]

        saved = {}

        for min_row, max_row, min_col, max_col in captured:

            anchor = worksheet.cell(row=min_row, column=min_col)

            saved[(min_row, max_row, min_col, max_col)] = (
                anchor.value, copy(anchor.font), copy(anchor.fill),
                copy(anchor.border), copy(anchor.alignment),
                anchor.number_format,
            )

            worksheet.unmerge_cells(
                start_row=min_row, start_column=min_col,
                end_row=max_row, end_column=max_col,
            )

        for column in reversed(to_delete):
            worksheet.delete_cols(column)

        for (min_row, max_row, min_col, max_col), (
            value, font, fill, border, alignment, number_format
        ) in saved.items():

            shifted_before_left_edge = sum(1 for c in to_delete if c < min_col)
            shifted_before_or_at_right_edge = sum(1 for c in to_delete if c <= max_col)

            new_min_col = min_col - shifted_before_left_edge
            new_max_col = max_col - shifted_before_or_at_right_edge

            if new_max_col < new_min_col:
                # The whole merge sat inside the deleted columns -
                # nothing of it survives. Not expected for a real
                # company sheet today (every merge extends into a
                # structural column, which is never a delete
                # candidate), but handled rather than silently
                # dropped if that ever stops being true.
                continue

            anchor = worksheet.cell(row=min_row, column=new_min_col)
            anchor.value = value
            anchor.font = font
            anchor.fill = fill
            anchor.border = border
            anchor.alignment = alignment
            anchor.number_format = number_format

            if new_max_col > new_min_col:
                worksheet.merge_cells(
                    start_row=min_row, start_column=new_min_col,
                    end_row=max_row, end_column=new_max_col,
                )

        return len(to_delete)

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
    def write_cohort_hours(
        worksheet: Worksheet, earlier_hours_by_email: dict
    ) -> set:
        """
        Writes the Total Cohort Hours column: each row is that
        participant's hours from earlier months (a fixed number) plus
        this month's live Total hours cell, e.g. "=37+R5", so a hand
        edit to this month still flows through. Added as the last
        column the first time; rewritten in place after that.

        Must run after anything that deletes columns
        (remove_technology_columns): openpyxl never rewrites formula
        references, so "=37+R5" would otherwise point at whatever
        moved into column R.

        Returns the emails on this sheet missing from
        earlier_hours_by_email - written as this month's hours only.
        """

        column_map = CompanyReport.get_column_mapping(worksheet)

        total_hours_column = column_map.get(normalize_text("Total hours"))

        if total_hours_column is None:
            return set()

        cohort_column = column_map.get(normalize_text(COHORT_HOURS_HEADER))

        if cohort_column is None:

            cohort_column = max(column_map.values()) + 1

            header = worksheet.cell(row=1, column=cohort_column)
            header.value = COHORT_HOURS_HEADER
            CompanyReport._copy_cell_style(
                worksheet.cell(row=1, column=total_hours_column), header
            )

        total_hours_letter = get_column_letter(total_hours_column)
        cohort_letter = get_column_letter(cohort_column)

        # Column widths don't move with delete_cols(), so this is set
        # every time, not only when the column is first added.
        worksheet.column_dimensions[cohort_letter].width = (
            worksheet.column_dimensions[total_hours_letter].width
        )

        participant_rows = CompanyReport.get_participant_rows(
            worksheet, column_map
        )

        missing = set()

        for email, row_number in participant_rows.items():

            if email not in earlier_hours_by_email:
                missing.add(email)

            earlier = int(earlier_hours_by_email.get(email, 0))

            cell = worksheet.cell(row=row_number, column=cohort_column)
            cell.value = f"={earlier}+{total_hours_letter}{row_number}"
            CompanyReport._copy_cell_style(
                worksheet.cell(row=row_number, column=total_hours_column), cell
            )

        grand_total_row = CompanyReport.find_grand_total_row(worksheet)

        if participant_rows and grand_total_row is not None:

            first_row = min(participant_rows.values())
            last_row = max(participant_rows.values())

            cell = worksheet.cell(row=grand_total_row, column=cohort_column)
            cell.value = (
                f"=SUM({cohort_letter}{first_row}:{cohort_letter}{last_row})"
            )
            CompanyReport._copy_cell_style(
                worksheet.cell(row=grand_total_row, column=total_hours_column),
                cell,
            )

        return missing

    @staticmethod
    def _copy_cell_style(source, dest) -> None:

        dest.font = copy(source.font)
        dest.fill = copy(source.fill)
        dest.border = copy(source.border)
        dest.alignment = copy(source.alignment)
        dest.number_format = source.number_format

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