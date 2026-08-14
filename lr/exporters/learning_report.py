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

        # --------------------------------------------------
        # Prepare lookup tables
        # --------------------------------------------------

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

        # --------------------------------------------------
        # Update each company worksheet
        # --------------------------------------------------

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