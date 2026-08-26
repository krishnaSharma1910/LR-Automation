"""
=========================================================
Learning Report Automation

Module:
    learning_report.py

Purpose:
    Generates the final Learning Report workbook
    from the company template.

Version:
    v2.0.0

Author:
    Krishna Sharma
=========================================================
"""

import re
from pathlib import Path
from shutil import copy2

from openpyxl import load_workbook

from lr.core.logger import Logger
from lr.reports.company_report import CompanyReport
from lr.exporters.excel_styles import CORRECTED_FILL
from config.company_sheet_mapping import COMPANY_SHEET_MAPPING

class LearningReport:
    """
    Generates the Learning Report workbook.
    """

    @staticmethod
    def build_output_filename(metadata) -> str:
        """
        Builds the output workbook's filename from the
        reporting cycle (cohort, phase, month, year) so
        that every technology run within the same cycle
        accumulates into one file, while a new cohort or
        month automatically gets a new file instead of
        colliding with the previous cycle's report.

        Deliberately excludes technology/session: those
        change per run within a cycle and are exactly what
        should accumulate into a single workbook.
        """

        def part(value, fallback):

            value = str(value).strip() if value else ""

            value = re.sub(r"[^\w\-]", "", value)

            return value or fallback

        cohort = part(metadata.cohort, "UnknownCohort")
        phase = part(metadata.phase, "UnknownPhase")
        month = part(metadata.month, "UnknownMonth")
        year = part(metadata.year, "UnknownYear")

        return (
            f"Learning_Report_Cohort{cohort}_Phase{phase}_"
            f"{month}{year}.xlsx"
        )

    @staticmethod
    def generate(
        template_path,
        output_path,
        final_attendance_df,
        review_candidates_df,
        ignored_df,
        suggestions_df,
        technology
    ):
        """
        Generates the final learning report.

        Each technology's Zoom report is processed in its own
        run of main.py. To let a single submittable workbook
        accumulate results across those runs (one technology
        column per run), the template is only copied on the
        first run for a given output_path; subsequent runs
        open and add to the existing output file instead of
        resetting it back to the blank template.
        """

        output_path = Path(output_path)

        try:

            if output_path.exists():

                Logger.info(
                    f"Existing report found - adding to {output_path.name}"
                )

            else:

                copy2(
                    template_path,
                    output_path
                )

            workbook = load_workbook(
                output_path
            )

        except PermissionError:

            raise PermissionError(
                f"Cannot open '{output_path.name}' - it looks like the "
                f"file is open in Excel (or another program). Please "
                f"close it and run this again."
            )

        processed_companies, skipped_companies = (
            LearningReport.apply_attendance_updates(
                workbook,
                final_attendance_df,
                review_candidates_df,
                ignored_df,
                suggestions_df,
                technology,
            )
        )

        # --------------------------------------------------
        # Save workbook
        # --------------------------------------------------

        try:

            workbook.save(output_path)

        except PermissionError:

            raise PermissionError(
                f"Cannot save '{output_path.name}' - it looks like the "
                f"file is open in Excel (or another program). Please "
                f"close it and run this again."
            )

        # --------------------------------------------------
        # Summary report
        # --------------------------------------------------

        Logger.info(
            f"Processed companies ({len(processed_companies)}):"
        )

        for company, sheet_name in processed_companies:
            Logger.info(f"  - {company} -> {sheet_name}")

        Logger.warning(
            f"Skipped companies ({len(skipped_companies)}):"
        )

        for company, reason in skipped_companies:
            Logger.warning(f"  - {company}: {reason}")

    @staticmethod
    def apply_attendance_updates(
        workbook,
        final_attendance_df,
        review_candidates_df,
        ignored_df,
        suggestions_df,
        technology,
    ):
        """
        Writes one technology's attendance values into every
        company worksheet the input file actually covers.
        Extracted out of generate() so the roster-snapshot
        generation path (lr/exporters/snapshot_report.py) can
        reuse the EXACT same per-company update logic against a
        workbook whose roster rows came from a
        ReportingCycleParticipant snapshot instead of a
        pre-baked template - see ROSTER_SNAPSHOTS.md Phase 2.
        Behavior is unchanged from before this was pulled out;
        generate() below still calls this the same way it always
        computed this loop inline.

        Returns (processed_companies, skipped_companies), the
        same shape generate() has always logged from this loop.
        """

        attendance_lookup = CompanyReport.build_attendance_lookup(
            final_attendance_df
        )

        review_lookup = CompanyReport.build_review_lookup(
            review_candidates_df
        )

        ignored_lookup = CompanyReport.build_ignored_lookup(
            ignored_df
        )

        corrected_lookup = CompanyReport.build_corrected_lookup(
            suggestions_df
        )

        companies = final_attendance_df["company"].unique()

        processed_companies = []
        skipped_companies = []

        for company in companies:

            if not str(company).strip():

                skipped_companies.append(
                    (company, "Blank company name")
                )

                continue

            sheet_name = COMPANY_SHEET_MAPPING.get(company)

            if sheet_name is None:

                reason = "No sheet mapping found"

                Logger.warning(f"{reason} for: {company}")

                skipped_companies.append((company, reason))

                continue

            if sheet_name not in workbook.sheetnames:

                reason = f"Worksheet '{sheet_name}' not found in template"

                Logger.warning(f"{reason} (company: {company})")

                skipped_companies.append((company, reason))

                continue

            worksheet = workbook[sheet_name]

            CompanyReport.update_attendance(
                worksheet=worksheet,
                attendance_lookup=attendance_lookup,
                review_lookup=review_lookup,
                ignored_lookup=ignored_lookup,
                corrected_lookup=corrected_lookup,
                technology=technology
            )

            CompanyReport.calculate_totals(worksheet)

            Logger.success(
                f"Updated worksheet '{sheet_name}' (company: {company})"
            )

            processed_companies.append((company, sheet_name))

        return processed_companies, skipped_companies

    @staticmethod
    def patch_participant_cell(
        output_path,
        worksheet_name: str,
        participant_email: str,
        technology_name: str,
        minutes: int,
        max_minutes: int | None,
    ) -> None:
        """
        Updates a single participant's attendance cell in an
        already-generated report workbook, without touching
        anything else in the file.

        For the reconciliation "approve" flow: an attendee who
        was unmatched (and so absent/blank) when the report was
        first generated has since been linked to a registered
        participant, and the file that's already sitting in
        data/output - the one /reporting-cycles/{id}/download
        actually streams - needs to reflect that too, not just
        the database. Re-running the full generate() pipeline
        for one cell would require the original source files and
        would touch every company's sheet again; this only opens
        the one sheet and writes the one cell.

        Marks the cell CORRECTED_FILL, same as an automatic
        email-reconciliation fix, since a human just confirmed
        this attendance by hand.

        Raises KeyError if the worksheet or participant row
        isn't found, ValueError if the technology has no column
        on that sheet, PermissionError if the file is open
        elsewhere - callers decide whether that's fatal or just
        worth warning about.
        """

        workbook = load_workbook(output_path)

        if worksheet_name not in workbook.sheetnames:

            raise KeyError(
                f"Worksheet '{worksheet_name}' not found in "
                f"{Path(output_path).name}"
            )

        worksheet = workbook[worksheet_name]

        column_map = CompanyReport.get_column_mapping(worksheet)

        participant_rows = CompanyReport.get_participant_rows(
            worksheet, column_map
        )

        row_number = participant_rows.get(
            participant_email.strip().lower()
        )

        if row_number is None:

            raise KeyError(
                f"{participant_email} not found on worksheet "
                f"'{worksheet_name}'"
            )

        technology_column = CompanyReport.find_technology_column(
            column_map, technology_name
        )

        if technology_column is None:

            raise ValueError(
                f"No '{technology_name}' column found on worksheet "
                f"'{worksheet_name}'."
            )

        cell = worksheet.cell(row=row_number, column=technology_column)
        cell.value = CompanyReport.apply_cap(minutes, max_minutes)
        cell.fill = CORRECTED_FILL

        CompanyReport.calculate_totals(worksheet)

        workbook.save(output_path)