import argparse
import csv
import re
from datetime import datetime

import pandas as pd
from pathlib import Path

from openpyxl import load_workbook

from config.settings import INPUT_DIR, OUTPUT_DIR, LOG_DIR
from config.participant_schema import CANONICAL_COLUMNS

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
from lr.reconciliation.name_reconciliation import NameReconciliation
from lr.reconciliation.reconciliation_lookup import ReconciliationLookup
from lr.rules.attendance_rules import (
    classify_unmatched_attendees
)


LMS_SIGNATURE_COLUMNS = {"email", "batch name", "module"}


def detect_report_type(file_path: Path) -> str:
    """
    Determines whether a file is a Zoom attendance report or
    an LMS engagement export by inspecting its actual content,
    not its extension - exports aren't consistently saved as
    the "expected" file type (the LMS export has shown up as
    both .xlsx and .csv), so the extension alone isn't a
    reliable signal.

    Returns "zoom", "lms", or "unknown".
    """

    suffix = file_path.suffix.lower()

    if suffix == ".csv":

        with open(
            file_path,
            mode="r",
            encoding="utf-8-sig",
            errors="replace",
            newline=""
        ) as handle:

            first_row = next(csv.reader(handle), [])

    elif suffix == ".xlsx":

        workbook = load_workbook(file_path, read_only=True)

        worksheet = workbook.active

        first_row = [
            cell.value for cell in next(worksheet.iter_rows(max_row=1), [])
        ]

        workbook.close()

    else:

        return "unknown"

    normalized = {
        str(cell).strip().lower()
        for cell in first_row
        if cell is not None
    }

    if "attendee report" in normalized:
        return "zoom"

    if LMS_SIGNATURE_COLUMNS.issubset(normalized):
        return "lms"

    return "unknown"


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

    master_file = next(
        (
            candidate
            for candidate in (
                Path("data/master/Participant_Master.xlsx"),
                Path("data/master/Participant_Master.csv")
            )
            if candidate.exists()
        ),
        None
    )

    if master_file is None:

        Logger.error(
            "Participant_Master.xlsx or Participant_Master.csv not "
            "found in data/master."
        )

        return False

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

    # SPOCs are registered participants (they have a normal
    # roster row), not unmatched attendees - but they're
    # company points of contact, not trainees, so their
    # attendance should never count toward the tally even if
    # they join a session. Folding them into ignored_df reuses
    # the same "Ignored" display/SUM-exclusion path already
    # used for unmatched attendees.
    spoc_df = participant_df.loc[
        participant_df["is_spoc"],
        [CANONICAL_COLUMNS["email"]]
    ].rename(columns={CANONICAL_COLUMNS["email"]: "email"})

    if not spoc_df.empty:

        ignored_df = pd.concat(
            [ignored_df, spoc_df],
            ignore_index=True
        )

        Logger.success(
            f"SPOCs (excluded from tally) : {len(spoc_df)}"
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
    # STEP 9.1 : Name-Based Reconciliation (suggest-only)
    # =====================================================
    #
    # For whatever's still unmatched after exact email and
    # username reconciliation, look for a similarly-named
    # registered participant as a lead for manual review.
    # Never applied to attendance - a name match is a much
    # weaker signal than a matching email username.

    name_suggestions_df, name_unmatched_df = (
        NameReconciliation.reconcile(
            unresolved_df,
            participant_df
        )
    )

    Logger.success(
        f"Name-Based Leads Found : "
        f"{name_suggestions_df['zoom_email'].nunique()}"
    )

    Logger.success(
        f"Still No Lead          : {len(name_unmatched_df)}"
    )

    print("\nName-Based Suggestions (for manual review only)\n")

    if name_suggestions_df.empty:

        print("None")

    else:

        print(name_suggestions_df)

    # =====================================================
    # STEP 9.2 : Apply Reconciliation Suggestions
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
        review_candidates_df=name_suggestions_df,
        ignored_df=ignored_df,
        suggestions_df=suggestions_df,
        technology=technology
    )

    return True


def process_zoom_report(zoom_file):
    """
    Processes a single technology's Zoom attendance report.

    Returns (success, output_path). success is True if a
    report was generated, False if the file was skipped for a
    known, already-logged reason (e.g. unrecognized
    technology) - output_path is None in that case. Raises on
    unexpected failures.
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

        return False, None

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

    succeeded = run_reconciliation_and_report(
        attendance_df=attendance_df,
        technology=metadata.technology,
        output_path=output_path
    )

    return succeeded, (output_path if succeeded else None)


def process_lms_report(lms_file, output_path=None):
    """
    Processes the LMS engagement export.

    Unlike a Zoom report, the LMS export carries no per-file
    cohort/phase/month metadata (no "Topic" line to parse) and
    spans multiple cohorts and months in one file. Instead, the
    reporting cycle (cohort + month/year) has to come from
    somewhere else - LMS is meant to be the last technology
    added to a cycle that's already been started by the
    Zoom-based runs.

    If output_path isn't given explicitly (run_batch passes it
    when it already knows, unambiguously, which cycle this
    batch's Zoom files targeted), it falls back to requiring
    exactly one existing report in data/output - which is
    ambiguous, and thus an error, whenever more than one
    cohort/month cycle's report exists at once (e.g. more than
    one month has been processed).

    Returns True if a report was generated, False if the file
    was skipped for a known, already-logged reason. Raises on
    unexpected failures.
    """

    Logger.info(f"Reading {lms_file.name}")

    if output_path is None:

        existing_outputs = list(
            OUTPUT_DIR.glob("Learning_Report_Cohort*.xlsx")
        )

        if len(existing_outputs) == 0:

            Logger.error(
                "No existing report found in data/output. Process at "
                "least one Zoom-based technology for this cohort/month "
                "first, so the LMS report knows which workbook to add to."
            )

            return False

        if len(existing_outputs) > 1:

            Logger.error(
                "Multiple reports found in data/output, and none was "
                "specified for this LMS file - can't tell which one it "
                "belongs to. Keep only the intended one in data/output, "
                "or run this LMS file as part of a batch alongside its "
                "cycle's Zoom files."
            )

            return False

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

        return False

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

        return False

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

    return run_reconciliation_and_report(
        attendance_df=attendance_df,
        technology="LMS",
        output_path=output_path
    )


def run_batch(folder):
    """
    Processes every .csv/.xlsx report found in folder
    automatically, one at a time - no manual copying into
    data/input needed. A file that fails (or is skipped for
    a known reason) is logged and the batch moves on to the
    next file rather than stopping; a summary at the end
    shows exactly what succeeded and what still needs
    attention, so a single file can be rerun manually
    (drop it alone in data/input, run `python main.py`)
    without repeating the whole batch.

    CSVs are processed before the LMS .xlsx, if present -
    LMS requires an existing output file for this cycle,
    which only exists once a Zoom-based technology has
    already been processed.
    """

    folder = Path(folder)

    if not folder.is_dir():

        Logger.error(f"Batch folder not found: {folder}")

        return

    candidate_files = sorted(folder.glob("*.csv")) + sorted(folder.glob("*.xlsx"))

    if not candidate_files:

        Logger.error(f"No .csv or .xlsx reports found in: {folder}")

        return

    results = []

    zoom_files = []

    lms_files = []

    for file_path in candidate_files:

        report_type = detect_report_type(file_path)

        if report_type == "zoom":
            zoom_files.append(file_path)
        elif report_type == "lms":
            lms_files.append(file_path)
        else:

            Logger.warning(
                f"{file_path.name}: doesn't look like a Zoom report or "
                f"an LMS export - skipping."
            )

            results.append({
                "file": file_path.name,
                "status": "skipped",
                "detail": "Unrecognized file type (not a Zoom report or LMS export)"
            })

    # Zoom-based technologies first, LMS last - LMS needs an
    # existing output file for this cycle, which only exists
    # once a Zoom-based technology has already been processed.
    batch_files = zoom_files + lms_files

    Logger.info(
        f"Batch processing {len(batch_files)} report(s) from:\n{folder}"
        + (
            f" ({len(candidate_files) - len(batch_files)} file(s) skipped "
            f"- unrecognized type)"
            if len(candidate_files) != len(batch_files)
            else ""
        )
    )

    # Output paths that this batch's own Zoom files targeted -
    # if they all agree on exactly one, that's unambiguously
    # the right report for this batch's LMS file(s) too, even
    # if other cycles' reports also happen to exist in
    # data/output right now.
    zoom_output_paths = set()

    for index, file_path in enumerate(batch_files, start=1):

        Logger.info(
            f"[{index}/{len(batch_files)}] Processing {file_path.name}"
        )

        try:

            if file_path in zoom_files:

                succeeded, output_path = process_zoom_report(file_path)

                if output_path:
                    zoom_output_paths.add(output_path)

            else:

                known_output_path = (
                    next(iter(zoom_output_paths))
                    if len(zoom_output_paths) == 1
                    else None
                )

                succeeded = process_lms_report(
                    file_path,
                    output_path=known_output_path
                )

            if succeeded:

                Logger.success(
                    f"[{index}/{len(batch_files)}] "
                    f"{file_path.name}: SUCCESS"
                )

                results.append({
                    "file": file_path.name,
                    "status": "success",
                    "detail": None
                })

            else:

                Logger.warning(
                    f"[{index}/{len(batch_files)}] "
                    f"{file_path.name}: SKIPPED (see log above for reason)"
                )

                results.append({
                    "file": file_path.name,
                    "status": "skipped",
                    "detail": "See log above for reason"
                })

        except Exception as exc:

            Logger.error(
                f"[{index}/{len(batch_files)}] "
                f"{file_path.name}: FAILED - {exc}"
            )

            results.append({
                "file": file_path.name,
                "status": "failed",
                "detail": str(exc)
            })

    print_batch_summary(results)

    write_batch_log(folder, results)


def print_batch_summary(results):

    succeeded = [r for r in results if r["status"] == "success"]

    needs_attention = [r for r in results if r["status"] != "success"]

    print("\n" + "=" * 60)
    print("BATCH SUMMARY")
    print("=" * 60)

    Logger.success(f"Succeeded       : {len(succeeded)}/{len(results)}")

    if needs_attention:

        Logger.warning(
            f"Needs attention : {len(needs_attention)}/{len(results)}"
        )

        for result in needs_attention:

            Logger.warning(
                f"  - {result['file']} ({result['status']}): "
                f"{result['detail']}"
            )

        print(
            "\nTo retry a single file: place it alone in data/input/ "
            "and run `python main.py`."
        )

    else:

        Logger.success("All files processed successfully.")


def write_batch_log(folder, results):

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    log_path = LOG_DIR / f"batch_{timestamp}.log"

    lines = [
        f"Batch folder : {folder}",
        f"Run time     : {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        ""
    ]

    for result in results:

        line = f"{result['status'].upper():10} {result['file']}"

        if result["detail"]:
            line += f" - {result['detail']}"

        lines.append(line)

    log_path.write_text("\n".join(lines), encoding="utf-8")

    Logger.info(f"Batch log written to: {log_path}")


def main():

    # =====================================================
    # STEP 1 : Locate Report
    # =====================================================

    Logger.info(f"Looking for reports in:\n{INPUT_DIR}")

    candidate_files = list(INPUT_DIR.glob("*.csv")) + list(
        INPUT_DIR.glob("*.xlsx")
    )

    if len(candidate_files) == 0:

        Logger.error(
            "No report found. Place one Zoom report or the LMS "
            "report in data/input."
        )

        return

    if len(candidate_files) > 1:

        Logger.error(
            "Multiple reports found. Keep only one report in the "
            "input folder."
        )

        return

    report_file = candidate_files[0]

    report_type = detect_report_type(report_file)

    if report_type == "zoom":

        process_zoom_report(report_file)

    elif report_type == "lms":

        process_lms_report(report_file)

    else:

        Logger.error(
            f"{report_file.name}: doesn't look like a Zoom report or "
            f"an LMS export - can't tell how to process it."
        )


if __name__ == "__main__":

    parser = argparse.ArgumentParser(
        description="Learning Report Automation"
    )

    parser.add_argument(
        "--batch",
        metavar="FOLDER",
        help=(
            "Process every .csv/.xlsx report in FOLDER "
            "automatically, one at a time, continuing past "
            "individual failures. Example: "
            "--batch \"data/Sample/June\""
        )
    )

    args = parser.parse_args()

    if args.batch:
        run_batch(args.batch)
    else:
        main()
