import re

import pandas as pd
from pathlib import Path

from config.settings import INPUT_DIR, OUTPUT_DIR

from lr.core.logger import Logger

from lr.parsers.zoom_parser import ZoomParser
from lr.parsers.lms_parser import LMSParser
from lr.parsers.participant_parser import ParticipantParser

from lr.metadata.metadata_parser import MetadataParser
from lr.mappers.attendance_updater import AttendanceUpdater
from lr.processors.duplicate_handler import DuplicateHandler
from lr.processors.attendance_processor import AttendanceProcessor
from lr.mappers.attendance_mapper import AttendanceMapper
from lr.reconciliation.email_reconciliation import EmailReconciliation
from lr.reconciliation.reconciliation_lookup import ReconciliationLookup
from lr.rules.attendance_rules import (
    classify_unmatched_attendees
)


def run_reconciliation_and_report(attendance_df, technology, output_path):
    """
    Takes a cleaned, deduplicated, rule-applied attendance
    dataframe (Email + minutes, Zoom-parser-shaped) through
    participant mapping, business classification, email
    reconciliation, and report generation.

    Shared by both the Zoom and LMS pipelines once each has
    produced attendance_df in this common shape - everything
    from here on (which report to update, who's registered,
    who needs review) works identically regardless of where
    the attendance came from.
    """

    # =====================================================
    # STEP 6 : Locate Participant Master
    # =====================================================

    master_file = Path("data/master/Participant_Master.xlsx")

    if not master_file.exists():

        Logger.error(
            "Participant_Master.xlsx not found in data/master."
        )

        return

    Logger.info(f"Reading {master_file.name}")

    # =====================================================
    # STEP 7 : Parse Participant Master
    # =====================================================

    participant_df, participant_stats = ParticipantParser.load(
        master_file
    )

    Logger.success(
        f"Participants Loaded : {participant_stats['total_records']}"
    )

    Logger.success(
        f"Unique Participants : {participant_stats['unique_participants']}"
    )

    Logger.success(
        f"Duplicates Removed  : {participant_stats['duplicates_removed']}"
    )

    print("\nParticipant Master\n")

    print(participant_df.head())

    # =====================================================
    # STEP 8 : Map Attendance
    # =====================================================

    mapped_df, unmatched_df, mapping_stats = AttendanceMapper.map(
        participant_df,
        attendance_df
    )

    Logger.success(
        f"Registered Participants : {mapping_stats['registered_participants']}"
    )

    Logger.success(
        f"Participants Present    : {mapping_stats['matched_participants']}"
    )

    Logger.success(
        f"Participants Absent     : {mapping_stats['absent_participants']}"
    )

    Logger.success(
        f"Unregistered Attendees  : {mapping_stats['unregistered_attendees']}"
    )

    print("\nMapped Attendance\n")

    print(mapped_df.head())

    print("\nUnregistered Attendees\n")

    print(unmatched_df.head())

    # =====================================================
    # STEP 8.1 : Business Classification
    # =====================================================

    ignored_df, review_df = classify_unmatched_attendees(
        unmatched_df
    )

    Logger.success(
        f"Ignored Attendees  : {len(ignored_df)}"
    )

    Logger.success(
        f"Needs Review       : {len(review_df)}"
    )

    print("\nIgnored Attendees\n")

    if ignored_df.empty:

        print("None")

    else:

        print(ignored_df)

    print("\nNeeds Review\n")

    if review_df.empty:

        print("None")

    else:

        print(review_df)

    # =====================================================
    # STEP 8.2 : Apply Previous Reconciliations
    # =====================================================

    from lr.parsers.reconciliation_parser import ReconciliationParser

    reconciliation_master_path = Path(
        "data/master/Reconciliation_Master.xlsx"
    )

    reconciliation_master_df = pd.DataFrame(
        columns=["zoom_email", "registered_email"]
    )

    if reconciliation_master_path.exists():

        reconciliation_master_df = ReconciliationParser.load(
            reconciliation_master_path
        )

    attendance_updates_df, remaining_df = ReconciliationLookup.apply(
        review_df,
        participant_df,
        reconciliation_master_df
    )

    Logger.success(
        f"Previously Reconciled : {len(attendance_updates_df)}"
    )

    Logger.success(
        f"Still Needs Review    : {len(remaining_df)}"
    )

    print("\nPreviously Reconciled\n")

    if attendance_updates_df.empty:

        print("None")

    else:

        print(attendance_updates_df)

    print("\nStill Needs Reconciliation\n")

    if remaining_df.empty:

        print("None")

    else:

        print(remaining_df)

    # =====================================================
    # STEP 8.3 : Attendance Update
    # =====================================================

    final_attendance_df = AttendanceUpdater.update(
        mapped_df,
        attendance_updates_df
    )

    Logger.success(
        f"Final Attendance Records : {len(final_attendance_df)}"
    )

    # =====================================================
    # STEP 9 : Email Reconciliation
    # =====================================================

    suggestions_df, unresolved_df, reconciliation_stats = (
        EmailReconciliation.reconcile(
            remaining_df,
            participant_df
        )
    )

    Logger.success(
        f"Suggestions Found : {reconciliation_stats['suggestions_found']}"
    )

    Logger.success(
        f"Still Unmatched   : {reconciliation_stats['still_unmatched']}"
    )

    print("\nReconciliation Suggestions\n")

    if suggestions_df.empty:

        print("No reconciliation suggestions found.")

    else:

        print(suggestions_df)

    print("\nStill Unmatched\n")

    if unresolved_df.empty:

        print("None")

    else:

        print(unresolved_df)

    # =====================================================
    # STEP 9.1 : Apply Reconciliation Suggestions
    # =====================================================
    #
    # Suggestions are unambiguous (exactly one candidate
    # participant per username), so they're safe to apply
    # directly rather than just being printed for reference.

    corrected_attendance_df = pd.DataFrame(
        columns=["email", "attendance_minutes"]
    )

    if not suggestions_df.empty:

        corrected_attendance_df = suggestions_df.rename(
            columns={"registered_email": "email"}
        )[["email", "attendance_minutes"]]

        final_attendance_df = AttendanceUpdater.update(
            final_attendance_df,
            corrected_attendance_df
        )

    Logger.success(
        f"Auto-Corrected (Email Reconciliation) : "
        f"{len(corrected_attendance_df)}"
    )

    from lr.exporters.learning_report import LearningReport

    Logger.info(f"Report output : {output_path}")

    LearningReport.generate(
        template_path="data/master/Company_Layout_Template.xlsx",
        output_path=output_path,
        final_attendance_df=final_attendance_df,
        remaining_df=unresolved_df,
        ignored_df=ignored_df,
        suggestions_df=suggestions_df,
        technology=technology
    )


def process_zoom_report(zoom_file):
    """
    Processes a single technology's Zoom attendance report.
    """

    Logger.info(f"Reading {zoom_file.name}")

    # =====================================================
    # STEP 2 : Extract Report Metadata
    # =====================================================

    metadata = MetadataParser.extract(zoom_file)

    Logger.success(f"Technology : {metadata.technology}")
    Logger.success(f"Cohort     : {metadata.cohort}")
    Logger.success(f"Phase      : {metadata.phase}")
    Logger.success(f"Session    : {metadata.session}")
    Logger.success(f"Month      : {metadata.month}")
    Logger.success(f"Year       : {metadata.year}")
    Logger.success(f"Duration   : {metadata.duration}")
    Logger.success(f"Meeting ID : {metadata.meeting_id}")

    if metadata.technology == "Unknown":

        Logger.error(
            f"Could not determine technology from topic: "
            f"'{metadata.topic}'"
        )

        Logger.error(
            "This report cannot be processed. If this is a new or "
            "renamed subject, add its keywords to "
            "config/technologies.py."
        )

        return

    # =====================================================
    # STEP 3 : Parse Zoom Attendance
    # =====================================================

    attendance_df = ZoomParser.load(zoom_file)

    Logger.success(f"Rows Loaded : {len(attendance_df)}")

    # =====================================================
    # STEP 4 : Aggregate Duplicate Attendance
    # =====================================================

    attendance_df, attendance_stats = DuplicateHandler.aggregate(
        attendance_df
    )

    Logger.success(
        f"Unique Participants : {attendance_stats['unique_participants']}"
    )

    Logger.success(
        f"Duplicate Records   : {attendance_stats['duplicate_records']}"
    )

    # =====================================================
    # STEP 5 : Apply Attendance Rules
    # =====================================================

    attendance_df = AttendanceProcessor.apply_rules(
        attendance_df,
        metadata.technology
    )

    print("\nProcessed Attendance\n")

    print(attendance_df.head())

    from lr.exporters.learning_report import LearningReport

    output_filename = LearningReport.build_output_filename(metadata)

    output_path = OUTPUT_DIR / output_filename

    run_reconciliation_and_report(
        attendance_df=attendance_df,
        technology=metadata.technology,
        output_path=output_path
    )


def process_lms_report(lms_file):
    """
    Processes the LMS engagement export.

    Unlike a Zoom report, the LMS export carries no per-file
    cohort/phase/month metadata (no "Topic" line to parse) and
    spans multiple cohorts and months in one file. Instead, the
    reporting cycle (cohort + month/year) is taken from the
    single existing accumulating report in data/output - LMS is
    meant to be the last technology added to a cycle that's
    already been started by the Zoom-based runs.
    """

    Logger.info(f"Reading {lms_file.name}")

    existing_outputs = list(
        OUTPUT_DIR.glob("Learning_Report_Cohort*.xlsx")
    )

    if len(existing_outputs) == 0:

        Logger.error(
            "No existing report found in data/output. Process at "
            "least one Zoom-based technology for this cohort/month "
            "first, so the LMS report knows which workbook to add to."
        )

        return

    if len(existing_outputs) > 1:

        Logger.error(
            "Multiple reports found in data/output. Keep only the "
            "one this LMS report belongs to, then run again."
        )

        return

    output_path = existing_outputs[0]

    cycle_match = re.match(
        r"Learning_Report_Cohort(?P<cohort>[\w\-]+?)_"
        r"Phase(?P<phase>[\w\-]+?)_"
        r"(?P<month>[A-Za-z]+)(?P<year>\d+)\.xlsx",
        output_path.name
    )

    if cycle_match is None:

        Logger.error(
            f"Could not parse reporting cycle from: {output_path.name}"
        )

        return

    cohort = cycle_match.group("cohort")
    month = cycle_match.group("month")
    year = cycle_match.group("year")

    Logger.success(f"Target report : {output_path.name}")
    Logger.success(f"Cohort        : {cohort}")
    Logger.success(f"Month         : {month} {year} (from target report)")

    # =====================================================
    # STEP 3 : Parse and Scope LMS Attendance
    # =====================================================
    #
    # The export is already scoped to one reporting month in
    # full - only cohort scoping is needed here. Company
    # scoping happens downstream via Participant_Master, same
    # as every other technology.

    attendance_df, lms_stats = LMSParser.load(
        lms_file,
        cohort=cohort
    )

    Logger.success(f"Rows Loaded (total)   : {lms_stats['total_rows']}")
    Logger.success(f"Rows Matched (Cohort) : {lms_stats['matched_rows']}")

    if attendance_df.empty:

        Logger.error(
            f"No LMS rows matched Cohort {cohort}. Nothing to report."
        )

        return

    # =====================================================
    # STEP 4 : Aggregate Duplicate Attendance
    # =====================================================

    attendance_df, attendance_stats = DuplicateHandler.aggregate(
        attendance_df
    )

    Logger.success(
        f"Unique Participants : {attendance_stats['unique_participants']}"
    )

    Logger.success(
        f"Duplicate Records   : {attendance_stats['duplicate_records']}"
    )

    # =====================================================
    # STEP 5 : Apply Attendance Rules
    # =====================================================
    #
    # LMS has no attendance cap (config/rules.py "LMS" has
    # max_minutes=None), unlike live sessions.

    attendance_df = AttendanceProcessor.apply_rules(
        attendance_df,
        "LMS"
    )

    print("\nProcessed LMS Attendance\n")

    print(attendance_df.head())

    run_reconciliation_and_report(
        attendance_df=attendance_df,
        technology="LMS",
        output_path=output_path
    )


def main():

    # =====================================================
    # STEP 1 : Locate Report
    # =====================================================

    Logger.info(f"Looking for reports in:\n{INPUT_DIR}")

    zoom_files = list(INPUT_DIR.glob("*.csv"))

    lms_files = list(INPUT_DIR.glob("*.xlsx"))

    total_files = len(zoom_files) + len(lms_files)

    if total_files == 0:

        Logger.error(
            "No report found. Place one Zoom report (.csv) or the "
            "LMS report (.xlsx) in data/input."
        )

        return

    if len(zoom_files) > 1 or len(lms_files) > 1 or (
        zoom_files and lms_files
    ):

        Logger.error(
            "Multiple reports found. Keep only one report in the "
            "input folder."
        )

        return

    if zoom_files:

        process_zoom_report(zoom_files[0])

    else:

        process_lms_report(lms_files[0])


if __name__ == "__main__":
    main()
