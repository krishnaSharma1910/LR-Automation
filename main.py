import argparse
import csv
import os
import re
import shutil
import tempfile
from datetime import datetime

import pandas as pd
from pathlib import Path

from openpyxl import load_workbook

from config.settings import INPUT_DIR, OUTPUT_DIR, LOG_DIR, MASTER_DIR
from config.participant_schema import CANONICAL_COLUMNS

from lr.core.logger import Logger

from lr.parsers.zoom_parser import ZoomParser
from lr.parsers.lms_parser import LMSParser

from lr.db.models import BatchRunFile
from lr.db.session import get_pipeline_session, get_session
from lr.db.repository import load_participants, load_reconciliation_mappings
from lr.db import write_path
from lr.exporters.cohort_hours import apply_cohort_hours
from lr.reports.company_report import CompanyReport, normalize_text

from lr.metadata.metadata_parser import MetadataParser
from lr.mappers.attendance_updater import AttendanceUpdater
from lr.processors.duplicate_handler import DuplicateHandler
from lr.mappers.attendance_mapper import AttendanceMapper
from lr.reconciliation.email_reconciliation import EmailReconciliation
from lr.reconciliation.name_reconciliation import NameReconciliation
from lr.reconciliation.reconciliation_lookup import ReconciliationLookup
from lr.rules.attendance_rules import (
    STAFF_DOMAIN_RULE_FOR_ZOOM,
    classify_unmatched_attendees,
    staff_by_domain,
)
from config.schema import ZOOM_COLUMNS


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


def _reconcile_and_report(
    attendance_df,
    technology,
    output_path,
    cycle_info,
    batch_run_file,
    db_session,
    excluded_attendees=None,
    guests=None,
    run_stats=None,
):
    """
    The pipeline itself, from participant mapping to report
    generation and the database write-path. Called only by
    run_reconciliation_and_report(), which owns the transaction:
    db_session here is always a PipelineSession, so every
    commit() below (and inside write_path / roster_snapshot) is
    only a flush, and nothing becomes durable unless the whole
    run succeeds. Returns True when a report was generated and
    everything was written, False when the run was skipped for a
    known, already-logged reason. Raises on anything else -
    nothing here swallows an exception any more (F3 in
    REVIEW_2026-09.md).
    """

    # =====================================================
    # STEP 5.5 : Resolve reporting cycle + roster snapshot
    # =====================================================
    #
    # If either of these raises (e.g. the database is unreachable),
    # the whole run fails here, before any Excel file is written
    # and before the more expensive reconciliation steps below even
    # start - and, like any failure in this function, nothing it
    # wrote so far (a just-created cycle, its snapshot) survives:
    # run_reconciliation_and_report() rolls the run back.
    #
    # A snapshot is captured ONLY when this call just created the
    # cycle (is_new_cycle) - never for an existing one, even if it
    # currently has zero snapshot rows. That second case is exactly
    # what every cycle that predates this feature looks like
    # (June/July/August 2026 - see ROSTER_SNAPSHOTS.md ground rule
    # 5): "does this cycle have a snapshot yet" cannot tell a brand
    # new cycle apart from a grandfathered one being touched again,
    # but "was this cycle row just created, right now" can. A
    # grandfathered cycle keeps roster_snapshot empty forever, and
    # generate_from_snapshot() below is written to cope with that
    # (see its own docstring) rather than ever auto-capturing one
    # itself.

    from lr.db.roster_snapshot import (
        SnapshotInvalidatedError,
        capture_snapshot,
        get_current_snapshot_rows,
    )

    reporting_cycle, is_new_cycle = write_path.get_or_create_reporting_cycle(
        db_session,
        cohort=cycle_info["cohort"],
        phase=cycle_info["phase"],
        month=cycle_info["month"],
        year=cycle_info["year"]
    )

    # Fails here, as early as possible - before the more expensive
    # reconciliation steps below even start - if an admin has reset
    # this cycle's snapshot and it hasn't been explicitly replaced
    # yet. No silent reuse of the invalidated rows, no silent
    # fallback to the live roster. See lr/db/roster_snapshot.py.
    if reporting_cycle.snapshot_status == "invalidated":
        raise SnapshotInvalidatedError(
            f"Reporting cycle {reporting_cycle.id}'s snapshot was reset and "
            f"has not been replaced yet - an admin needs to capture a "
            f"replacement snapshot before this cycle can be processed again."
        )

    if is_new_cycle:
        capture_snapshot(db_session, reporting_cycle.id)

    roster_snapshot = get_current_snapshot_rows(db_session, reporting_cycle.id)

    snapshot_participant_ids = {
        row.participant_id for row in roster_snapshot
    }

    # =====================================================
    # STEP 6/7 : Load Participants (database-backed)
    # =====================================================
    #
    # Participant_Master.xlsx is no longer read directly here -
    # the database is now the system of record for who's
    # registered. Roster edits (new participants, SPOC flags,
    # drop-outs) take effect after being re-imported via
    # lr/db/backfill.py, not immediately on editing the Excel
    # file. See lr/db/repository.py for the read-path.

    Logger.info("Reading participants from database")

    participant_df, participant_stats = load_participants(db_session)

    if participant_df.empty:

        Logger.error(
            "No active participants found in the database. Run "
            "`python -m lr.db.backfill` at least once to load the "
            "roster."
        )

        return False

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

    # =====================================================
    # STEP 8.05 : Leave out staff and trainers
    # =====================================================
    #
    # excluded_attendees ({email: reason}) only ever removes an
    # attendee no registered participant matched - see
    # STAFF_REASON in lr/rules/attendance_rules.py. They are
    # counted, not queued for review. An address with a saved
    # mapping to a participant (applied in STEP 8.2 below) is a
    # match too, so it is never left out either.

    reconciliation_master_df = load_reconciliation_mappings(db_session)

    mapped_emails = (
        set(reconciliation_master_df["zoom_email"])
        if "zoom_email" in reconciliation_master_df.columns else set()
    )

    excluded_counts = {}
    left_out = {}

    if excluded_attendees and not unmatched_df.empty:

        excluded_reasons = unmatched_df["email"].map(
            lambda email: (
                None if str(email).strip().lower() in mapped_emails
                else excluded_attendees.get(str(email).strip().lower())
            )
        )

        for email, reason in zip(unmatched_df["email"], excluded_reasons):
            if isinstance(reason, str):
                left_out[email] = reason
                excluded_counts[reason] = excluded_counts.get(reason, 0) + 1

        unmatched_df = unmatched_df[excluded_reasons.isna()].reset_index(drop=True)

        for reason, count in excluded_counts.items():
            Logger.success(f"Left out ({reason}) : {count}")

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
    #
    # Same database-backed swap as participants above -
    # Reconciliation_Master.xlsx is no longer read directly
    # (reconciliation_master_df is loaded in STEP 8.05 above).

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

    # A suggestion a reviewer already rejected stays rejected when
    # the file is processed again; it no longer flags anyone "Review".
    rejected = write_path.rejected_review_emails(
        db_session, reporting_cycle, technology
    )

    if rejected and not name_suggestions_df.empty:
        name_suggestions_df = name_suggestions_df[
            ~name_suggestions_df["zoom_email"].str.strip().str.lower().isin(rejected)
        ]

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

    # =====================================================
    # STEP 10 : Persist to database (write-path)
    # =====================================================
    #
    # Part of the same unit of work as everything above: a
    # failure here raises, run_reconciliation_and_report() rolls
    # the whole run back and restores the report file, and the
    # caller sees a failure. This used to be wrapped in a
    # catch-all that logged the error and still returned True,
    # leaving attendance written but the rest missing (F3 in
    # REVIEW_2026-09.md).

    write_path.set_reporting_cycle_output_filename(
        db_session, reporting_cycle, Path(output_path).name
    )

    technology_lookup = write_path.build_technology_lookup(
        db_session
    )

    # Scoped to this cycle's SNAPSHOT, not every currently-
    # active participant - otherwise an AttendanceRecord could
    # exist for someone with no ReportingCycleParticipant row
    # in this cycle (e.g. added to the roster after this
    # cycle's snapshot froze), a mismatch between the two
    # tables that would defeat the point of freezing a roster.
    # SPOCs are already excluded from roster_snapshot itself
    # (capture_snapshot() excludes them, same as inactive
    # participants), so they're correctly excluded here too -
    # consistent with SPOCs never appearing in a report row or
    # an analytics query either.
    #
    # A cycle that predates this feature (June/July/August
    # 2026 - is_new_cycle was False and it has NO snapshot at
    # all, by design) is a different situation, not a "snapshot
    # empty, so scope to nothing" bug: there is no snapshot for
    # it, ever, so there is nothing to be strict about relative
    # to. Falling back to the full live roster there is exactly
    # PRE-cutover behavior, preserved on purpose - not a
    # snapshot being silently overridden or replaced, since one
    # never existed for that cycle to begin with.
    if roster_snapshot:
        snapshot_scoped_participant_df = participant_df[
            participant_df["participant_id"].isin(snapshot_participant_ids)
        ]
    else:
        snapshot_scoped_participant_df = participant_df

    write_path.write_attendance(
        db_session,
        participant_df=snapshot_scoped_participant_df,
        final_attendance_df=final_attendance_df,
        review_candidates_df=name_suggestions_df,
        ignored_df=ignored_df,
        suggestions_df=suggestions_df,
        technology_name=technology,
        technology_lookup=technology_lookup,
        reporting_cycle=reporting_cycle,
        batch_run_file=batch_run_file,
        session_date=cycle_info.get("session_date"),
    )

    write_path.promote_reconciliation_suggestions(
        db_session,
        suggestions_df,
        approved_by="auto: username match"
    )

    write_path.write_unmatched_attendees(
        db_session,
        ignored_df=ignored_df,
        name_unmatched_df=name_unmatched_df,
        name_suggestions_df=name_suggestions_df,
        technology_name=technology,
        technology_lookup=technology_lookup,
        reporting_cycle=reporting_cycle,
        batch_run_file=batch_run_file,
        session_date=cycle_info.get("session_date"),
    )

    write_path.close_left_out_attendees(
        db_session,
        left_out,
        technology_name=technology,
        technology_lookup=technology_lookup,
        reporting_cycle=reporting_cycle,
        session_date=cycle_info.get("session_date"),
    )

    # Teams guests who joined with no email - nothing above can
    # match them, so they go straight to the review queue.
    guests_queued = write_path.write_guest_attendees(
        db_session,
        guests or [],
        technology_name=technology,
        technology_lookup=technology_lookup,
        reporting_cycle=reporting_cycle,
        session_date=cycle_info.get("session_date"),
        batch_run_file=batch_run_file,
    )

    if run_stats is not None:

        review_emails = set(name_unmatched_df["email"]) if "email" in name_unmatched_df.columns else set()

        if not name_suggestions_df.empty:
            review_emails |= set(name_suggestions_df["zoom_email"])

        run_stats.update({
            "reporting_cycle_id": reporting_cycle.id,
            "registered_participants": int(mapping_stats["registered_participants"]),
            "matched_participants": int(mapping_stats["matched_participants"]),
            "previously_reconciled": len(attendance_updates_df),
            "auto_corrected": len(corrected_attendance_df),
            "left_out": dict(excluded_counts),
            "queued_for_review": len(review_emails),
            "guests_queued": guests_queued,
        })

    # The report is written after the database, not before: when a
    # technology ran more than once this month, its numbered session
    # columns are rebuilt from the stored records - which need this
    # file's session in them (see lr/reports/session_columns.py).
    # Still one unit of work: run_reconciliation_and_report() rolls
    # the database back and restores the file if anything fails.
    from lr.exporters.snapshot_report import (
        ensure_slim_template,
        generate_from_snapshot,
    )

    Logger.info(f"Report output : {output_path}")

    # LOAD-BEARING, same as STEP 5.5 above. Reads this cycle's roster from
    # roster_snapshot (captured above), never from the live
    # participant table - see ROSTER_SNAPSHOTS.md. Builds the
    # slimmed, layout-only template once, lazily, the first time
    # it's needed; the real Company_Layout_Template.xlsx is never
    # written to.
    slim_template_path = ensure_slim_template(
        MASTER_DIR / "Company_Layout_Template.xlsx",
        MASTER_DIR / "Company_Layout_Template.slim.xlsx",
    )

    generate_from_snapshot(
        db_session,
        reporting_cycle.id,
        slim_template_path,
        output_path,
        final_attendance_df=final_attendance_df,
        review_candidates_df=name_suggestions_df,
        ignored_df=ignored_df,
        suggestions_df=suggestions_df,
        technology=technology,
        technology_row=technology_lookup.get(normalize_text(technology)),
    )

    if batch_run_file is not None:

        write_path.finish_batch_run_file(
            db_session,
            # This run's own copy of the row: the success status
            # commits or rolls back together with the data it
            # describes, never separately.
            db_session.get(BatchRunFile, batch_run_file.id),
            status="success",
            detail=cycle_info.get("note"),
            reporting_cycle=reporting_cycle,
            technology=technology_lookup.get(
                normalize_text(technology)
            ),
            detected_label=technology
        )

    return True


def run_reconciliation_and_report(
    attendance_df,
    technology,
    output_path,
    cycle_info,
    batch_run_file=None,
    db_session=None,
    excluded_attendees=None,
    guests=None,
    run_stats=None,
):
    """
    Runs one file's attendance through the pipeline
    (_reconcile_and_report() below) as a single unit of work.

    All or nothing (F3 in REVIEW_2026-09.md): every database write
    the run makes - the reporting cycle, its roster snapshot, the
    report filename, attendance, promoted reconciliation mappings,
    unmatched attendees, and this file's batch-history success
    status - goes through one PipelineSession and is committed
    once, at the end. If anything fails, or the run is skipped
    (returns False), all of it is rolled back and the report file
    is put back exactly as it was before the run (or removed, if
    this run created it), so the database and the file never
    disagree. The exception is re-raised; run_batch() records the
    file as failed in batch history.

    Nothing about a successful run changes: the same steps run in
    the same order and write the same rows and the same file.

    cycle_info (cohort/phase/month/year) is required: report
    generation reads this cycle's roster from its frozen
    ReportingCycleParticipant snapshot (see ROSTER_SNAPSHOTS.md).

    db_session, when given (batch runs pass their own), is the
    caller's session - used here only to pick the database to run
    against and to refresh batch_run_file afterwards. The run
    itself always uses its own PipelineSession, so batch history
    the caller records (the BatchRun, a failed file) is never
    rolled back along with a failed run.

    The last three are for Teams attendance
    (lr/api/services/teams_attendance_service.py), and for Zoom's
    staff rule once it is switched on:
    excluded_attendees ({email: reason}) leaves those attendees out
    when no registered participant matched them - counted, never
    queued; guests (Teams identities with no email) are queued for
    review in the same transaction; run_stats, a dict, is filled
    with the run's counts.
    """

    run_session = get_pipeline_session(
        db_session.get_bind() if db_session is not None else None
    )

    report_file = _ReportFileGuard(output_path)

    try:

        succeeded = _reconcile_and_report(
            attendance_df,
            technology,
            output_path,
            cycle_info,
            batch_run_file,
            run_session,
            excluded_attendees=excluded_attendees,
            guests=guests,
            run_stats=run_stats,
        )

        if succeeded:
            run_session.commit_run()
        else:
            run_session.rollback()
            report_file.restore()

    except BaseException:

        run_session.rollback()
        report_file.restore()
        raise

    finally:

        run_session.close()
        report_file.discard_backup()

    if succeeded and batch_run_file is not None and db_session is not None:
        # The caller's copy still says "running" - the success
        # status was committed through the run's own session.
        db_session.refresh(batch_run_file)

    return succeeded


class _ReportFileGuard:
    """
    Remembers what the report file looked like before a run, so a
    failed run can put it back. A copy of the existing file is
    kept in the system temp directory (never next to the report,
    where the LMS step's Learning_Report_Cohort*.xlsx glob could
    pick it up); a file that didn't exist yet is simply removed on
    restore.
    """

    def __init__(self, output_path):

        self.path = Path(output_path)
        self.existed = self.path.is_file()
        self.backup = None

        if self.existed:
            handle, name = tempfile.mkstemp(suffix=".xlsx")
            os.close(handle)
            self.backup = Path(name)
            shutil.copy2(self.path, self.backup)

    def restore(self):

        if self.backup is not None:
            shutil.copy2(self.backup, self.path)
        else:
            self.path.unlink(missing_ok=True)

    def discard_backup(self):

        if self.backup is not None:
            self.backup.unlink(missing_ok=True)
            self.backup = None


class FileSkipped(Exception):
    """
    A file deliberately not processed, for a reason the person
    uploading it can act on - carried to the upload results and
    batch history verbatim, instead of "See log above for reason".
    """


def process_zoom_report(
    zoom_file, batch_run_file=None, db_session=None, batch_cohort_phase=None
):
    """
    Processes a single technology's Zoom attendance report.

    Returns (success, output_path). success is True if a
    report was generated, False if the file was skipped for a
    known, already-logged reason (e.g. unrecognized
    technology) - output_path is None in that case. Raises on
    unexpected failures.

    batch_run_file, when given, tags any attendance/
    reconciliation records this run writes to the database with
    which ingested file produced them (see lr/db/write_path.py).

    batch_cohort_phase, when given, is the one (cohort, phase) every
    other Zoom file in the same upload names. A Topic that leaves
    the cohort or phase out (November 2026's second Cyber Security
    session: "WWRT | Advanced Tech Webinar | Cybersecurity | ...")
    takes it from there, with a note. With no such agreement to
    fall back on, the file is skipped (FileSkipped) - never filed
    under a blank cohort.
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

    notes = [metadata.month_note] if metadata.month_note else []

    if not (metadata.cohort and metadata.phase):

        missing = " and ".join(
            name for name, value in
            (("cohort", metadata.cohort), ("phase", metadata.phase))
            if not value
        )

        if batch_cohort_phase is None:
            raise FileSkipped(
                f"The Zoom Topic names no {missing}, and the other files in "
                f"this upload don't agree on one to use. Upload it together "
                f"with the same cohort's other files."
            )

        metadata.cohort = metadata.cohort or batch_cohort_phase[0]
        metadata.phase = metadata.phase or batch_cohort_phase[1]

        notes.append(
            f"Topic names no {missing} - used Cohort {metadata.cohort} "
            f"Phase {metadata.phase} from the other files in this upload."
        )

    for note in notes:
        Logger.warning(note)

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

    Logger.success(
        f"Same connection counted once (two devices, same minute) : "
        f"{attendance_stats['same_connection_copies']}"
    )

    # =====================================================
    # STEP 5 : Attendance Rules
    # =====================================================
    #
    # The per-technology minute cap is no longer applied here.
    # attendance_df carries the raw (deduplicated but uncapped)
    # duration all the way through reconciliation, so the true
    # observed duration survives into AttendanceRecord.raw_minutes.
    # The cap is applied at the point a report value is actually
    # decided (CompanyReport.resolve_attendance), not before.

    print("\nProcessed Attendance\n")

    print(attendance_df.head())

    from lr.exporters.learning_report import LearningReport

    output_filename = LearningReport.build_output_filename(metadata)

    output_path = OUTPUT_DIR / output_filename

    cycle_info = {
        "cohort": metadata.cohort,
        "phase": metadata.phase,
        "month": metadata.month,
        "year": metadata.year,
        # Which session of this technology this file is, when it
        # ran more than once this month (see
        # AttendanceRecord.session_date).
        "session_date": metadata.session_date,
        # Shown against this file in batch history and the upload
        # results, so anything taken from somewhere other than the
        # Topic is never a silent decision.
        "note": " ".join(notes) or None
    }

    succeeded = run_reconciliation_and_report(
        attendance_df=attendance_df,
        technology=metadata.technology,
        output_path=output_path,
        cycle_info=cycle_info,
        batch_run_file=batch_run_file,
        db_session=db_session,
        excluded_attendees=(
            staff_by_domain(attendance_df[ZOOM_COLUMNS["email"]])
            if STAFF_DOMAIN_RULE_FOR_ZOOM else None
        ),
    )

    return succeeded, (output_path if succeeded else None)


def process_lms_report(
    lms_file, output_path=None, batch_run_file=None, db_session=None, cycle=None
):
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

    cycle, when given, is the ReportingCycle the LMS file was
    explicitly sent to (run_batch()'s lms_reporting_cycle_id). Its
    own cohort/phase/month/year are used, rather than read back out
    of output_path's filename - the filename is a cleaned-up copy of
    them and doesn't always parse back to the same values. A file
    with no rows for its cohort then raises FileSkipped, so the
    upload page can say so.

    Returns True if a report was generated, False if the file
    was skipped for a known, already-logged reason. Raises on
    unexpected failures.
    """

    Logger.info(f"Reading {lms_file.name}")

    if cycle is not None:
        return _process_lms_rows(
            lms_file, output_path, batch_run_file, db_session,
            cycle.cohort, cycle.phase, cycle.month, cycle.year,
            chosen=True,
        )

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

    return _process_lms_rows(
        lms_file, output_path, batch_run_file, db_session,
        cycle_match.group("cohort"), cycle_match.group("phase"),
        cycle_match.group("month"), cycle_match.group("year"),
        chosen=False,
    )


def _process_lms_rows(
    lms_file, output_path, batch_run_file, db_session,
    cohort, phase, month, year, chosen,
):
    """process_lms_report() once its reporting cycle is known."""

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

        if chosen:
            raise FileSkipped(
                f"No rows in this LMS export are for Cohort {cohort}. Check "
                f"the report chosen under \"Report for LMS files\"."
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
    # STEP 5 : Attendance Rules
    # =====================================================
    #
    # No cap applied here - see the equivalent note in
    # process_zoom_report(). LMS itself has no cap anyway
    # (config/rules.py "LMS" has max_minutes=None).

    print("\nProcessed LMS Attendance\n")

    print(attendance_df.head())

    cycle_info = {
        "cohort": cohort,
        "phase": phase,
        "month": month,
        "year": year
    }

    return run_reconciliation_and_report(
        attendance_df=attendance_df,
        technology="LMS",
        output_path=output_path,
        cycle_info=cycle_info,
        batch_run_file=batch_run_file,
        db_session=db_session
    )


def _batch_cohort_phase(zoom_files):
    """
    The one (cohort, phase) this batch's Zoom Topics agree on, for a
    file whose Topic leaves them out (see process_zoom_report()).
    None when no file names both, or files name different ones -
    there is then nothing safe to fill in.
    """

    named = set()

    for file_path in zoom_files:
        try:
            metadata = MetadataParser.extract(file_path)
        except Exception:
            continue
        if metadata.cohort and metadata.phase:
            named.add((metadata.cohort, metadata.phase))

    return next(iter(named)) if len(named) == 1 else None


def _lms_skip_reason(zoom_output_paths):
    """
    Why an LMS file in a batch couldn't be placed, in words the
    upload page can show - the LMS export names no month itself,
    so it joins whichever single report this batch's Zoom files
    went to (see process_lms_report()).
    """

    # Whole reports, not just months: November 2026's upload split
    # into Cohort 6 Phase 2 and a blank-cohort report, both
    # "November 2026".
    reports = sorted(
        f"Cohort {match.group('cohort')} Phase {match.group('phase')} - "
        f"{match.group('month')} {match.group('year')}"
        for match in (
            re.match(
                r"Learning_Report_Cohort(?P<cohort>[\w\-]*?)_Phase(?P<phase>[\w\-]*?)_"
                r"(?P<month>[A-Za-z]+)(?P<year>\d{4})\.xlsx$",
                path.name,
            )
            for path in zoom_output_paths
        )
        if match
    )

    if len(reports) > 1:
        return (
            f"This upload's Zoom files went to more than one report "
            f"({'; '.join(reports)}), so the LMS file couldn't tell which "
            f"to join. Upload it again with one report's Zoom files."
        )

    return (
        "The LMS export doesn't say which month it belongs to. Choose its "
        "report under \"Report for LMS files\" on the Upload page (or "
        "--lms-report on the command line) and run it again, or include "
        "that month's Zoom files."
    )


def _cycle_label(cycle) -> str:
    return f"Cohort {cycle.cohort} Phase {cycle.phase} - {cycle.month} {cycle.year}"


def _lms_target(db_session, reporting_cycle_id):
    """
    The report an LMS file was explicitly sent to (the Upload page's
    "Report for LMS files" picker, or --lms-report) - the answer to
    "which month?" that the LMS export itself can't give. Returns
    (cycle, report path, rebuild).

    rebuild is True for a cycle with a frozen roster snapshot - every
    cycle since September 2026. Its LMS file is then run against a
    scratch copy of the template (so its attendance is stored), and
    the real report is rebuilt from the database afterwards
    (_finish_lms_target()), exactly as Regenerate does. That one step
    covers a report missing from disk (Render wipes it on every
    deploy), a report whose LMS column an earlier Zoom-only upload
    trimmed away, and keeping every other technology's column.

    Older cycles (no snapshot) can't be rebuilt, so their LMS file is
    added to the report on disk the old way. Raises FileSkipped, with
    a reason the upload page shows, when the report can't be used.
    """

    from lr.db.models import ReportingCycle

    cycle = db_session.get(ReportingCycle, reporting_cycle_id)

    if cycle is None:
        raise FileSkipped("The report chosen for the LMS file no longer exists.")

    if not (str(cycle.cohort or "").strip() and str(cycle.phase or "").strip()):
        raise FileSkipped(
            f"{_cycle_label(cycle)} has no cohort or phase, so the LMS "
            f"export's rows for it can't be picked out. Choose that cohort's "
            f"own report."
        )

    if not cycle.output_filename:
        raise FileSkipped(
            f"{_cycle_label(cycle)} has no report yet - upload that month's "
            f"Zoom files first."
        )

    output_path = OUTPUT_DIR / cycle.output_filename

    if cycle.snapshot_status == "frozen":
        return cycle, output_path, True

    if output_path.exists():
        return cycle, output_path, False

    raise FileSkipped(
        f"The {_cycle_label(cycle)} report isn't on the server and this month "
        f"has no roster snapshot to rebuild it from. Upload the LMS file "
        f"together with that month's Zoom files."
    )


def _finish_lms_target(db_session, reporting_cycle_id, output_path):
    """Rebuilds the chosen report from the database - every stored
    technology, LMS included now - see _lms_target()."""

    from lr.exporters.snapshot_report import ensure_slim_template, regenerate_cycle

    db_session.expire_all()

    # The LMS attendance is already committed by now. A failed
    # rebuild leaves the previous report as it was (regenerate_cycle()
    # only replaces it once the new one is complete) - say both.
    try:
        regenerate_cycle(
            db_session,
            reporting_cycle_id,
            ensure_slim_template(
                MASTER_DIR / "Company_Layout_Template.xlsx",
                MASTER_DIR / "Company_Layout_Template.slim.xlsx",
            ),
            output_path,
        )
    except Exception as exc:
        raise RuntimeError(
            f"The LMS attendance was saved, but rebuilding the report failed "
            f"({exc}). The previous report is unchanged - use Regenerate on "
            f"the Reports page to try again."
        ) from exc

    Logger.info(f"Rebuilt {output_path.name} from the database with the new LMS data")


def _stored_technologies(db_session, reporting_cycle_id) -> set:
    """Every technology with attendance stored for this cycle."""

    from sqlalchemy import select

    from lr.db.models import AttendanceRecord, Technology

    return set(
        db_session.execute(
            select(Technology.name)
            .join(AttendanceRecord, AttendanceRecord.technology_id == Technology.id)
            .where(AttendanceRecord.reporting_cycle_id == reporting_cycle_id)
            .distinct()
        ).scalars()
    )


def _cycle_id_for_report(report_filename) -> int:
    """--lms-report: the reporting cycle whose report has this
    filename. Raises ValueError, listing what exists, if none."""

    from sqlalchemy import select

    from lr.db.models import ReportingCycle

    name = Path(report_filename).name
    session = get_session()

    try:
        cycles = session.execute(
            select(ReportingCycle.id, ReportingCycle.output_filename)
            .where(ReportingCycle.output_filename.is_not(None))
        ).all()
    finally:
        session.close()

    for cycle_id, output_filename in cycles:
        if output_filename == name:
            return cycle_id

    known = "\n  ".join(sorted(f for _, f in cycles)) or "(none)"
    raise ValueError(f"No report named {name}. Reports:\n  {known}")


def run_batch(folder, display_names=None, lms_reporting_cycle_id=None):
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

    display_names maps an on-disk filename to the name to show
    in logs, results and BatchRunFile history. The API stores
    uploads under generated names (never the client's filename -
    see lr/api/services/file_processing_service.py) and passes
    the original names here; the CLI passes nothing and sees
    its files' real names.

    lms_reporting_cycle_id sends this batch's LMS file(s) to that
    cycle's report instead of the one its Zoom files went to - the
    only way to run an LMS file on its own once more than one
    month's report exists (see _lms_target()). Ignored when the batch
    has no LMS file.
    """

    def label(file_path):
        return (display_names or {}).get(file_path.name, file_path.name)

    folder = Path(folder)

    if not folder.is_dir():

        Logger.error(f"Batch folder not found: {folder}")

        return

    candidate_files = sorted(folder.glob("*.csv")) + sorted(folder.glob("*.xlsx"))

    if not candidate_files:

        Logger.error(f"No .csv or .xlsx reports found in: {folder}")

        return

    db_session = get_session()

    batch_run = write_path.start_batch_run(db_session, folder)

    results = []

    zoom_files = []

    lms_files = []

    # file -> its BatchRunFile row, created up front (even for
    # skipped/unrecognized files) so every file this batch
    # touched has a database record, not just the successful
    # ones.
    batch_run_files = {}

    for file_path in candidate_files:

        report_type = detect_report_type(file_path)

        batch_run_files[file_path] = write_path.create_batch_run_file(
            db_session, batch_run, label(file_path), report_type
        )

        if report_type == "zoom":
            zoom_files.append(file_path)
        elif report_type == "lms":
            lms_files.append(file_path)
        else:

            Logger.warning(
                f"{label(file_path)}: doesn't look like a Zoom report or "
                f"an LMS export - skipping."
            )

            write_path.finish_batch_run_file(
                db_session,
                batch_run_files[file_path],
                status="skipped",
                detail="Unrecognized file type (not a Zoom report or LMS export)"
            )

            results.append({
                "file": label(file_path),
                "status": "skipped",
                "detail": "Unrecognized file type (not a Zoom report or LMS export)"
            })

    # A report choice only means anything for an LMS file - one left
    # selected on the Upload page must not change a Zoom-only batch
    # (its end-of-batch column trim, below).
    if not lms_files:
        lms_reporting_cycle_id = None

    # Zoom-based technologies first, LMS last - LMS needs an
    # existing output file for this cycle, which only exists
    # once a Zoom-based technology has already been processed.
    batch_files = zoom_files + lms_files

    batch_cohort_phase = _batch_cohort_phase(zoom_files)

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

    # Which technologies actually had a successfully processed file
    # this run, per output file - used after the loop to drop any
    # OTHER technology column from that report (see
    # ARCHITECTURE_CONTRACT.md's 2026-10 entry): a technology with
    # no file this cycle no longer shows up as an always-empty
    # column. Keyed by output_path rather than assumed singular,
    # since nothing stops a batch folder from covering more than
    # one reporting cycle at once (each cycle's own report should
    # only lose the technologies absent from ITS OWN files).
    technologies_by_output_path: dict = {}
    cycle_id_by_output_path: dict = {}

    for index, file_path in enumerate(batch_files, start=1):

        Logger.info(
            f"[{index}/{len(batch_files)}] Processing {label(file_path)}"
        )

        batch_run_file = batch_run_files[file_path]

        skip_detail = "See log above for reason"

        try:

            if file_path in zoom_files:

                succeeded, output_path = process_zoom_report(
                    file_path,
                    batch_run_file=batch_run_file,
                    db_session=db_session,
                    **(
                        {"batch_cohort_phase": batch_cohort_phase}
                        if batch_cohort_phase else {}
                    ),
                )

                if output_path:
                    zoom_output_paths.add(output_path)

            else:

                lms_rebuild = False
                lms_cycle = None

                if lms_reporting_cycle_id is not None:
                    lms_cycle, known_output_path, lms_rebuild = _lms_target(
                        db_session, lms_reporting_cycle_id
                    )
                else:
                    known_output_path = (
                        next(iter(zoom_output_paths))
                        if len(zoom_output_paths) == 1
                        else None
                    )

                if lms_rebuild:

                    # Run against a scratch copy (same filename, as
                    # the cycle's output_filename is set from it):
                    # only the stored attendance from this run is
                    # kept, then the real report is rebuilt.
                    with tempfile.TemporaryDirectory() as scratch:

                        succeeded = process_lms_report(
                            file_path,
                            output_path=Path(scratch) / known_output_path.name,
                            batch_run_file=batch_run_file,
                            db_session=db_session,
                            cycle=lms_cycle,
                        )

                    if succeeded:
                        _finish_lms_target(
                            db_session, lms_reporting_cycle_id, known_output_path
                        )

                else:

                    succeeded = process_lms_report(
                        file_path,
                        output_path=known_output_path,
                        batch_run_file=batch_run_file,
                        db_session=db_session,
                        cycle=lms_cycle,
                    )

                # Only the "which report?" failures get the specific
                # wording; anything else (e.g. no rows for this cohort)
                # keeps pointing at the log.
                if not succeeded and lms_reporting_cycle_id is None and (
                    len(zoom_output_paths) > 1
                    or (
                        not zoom_output_paths
                        and len(list(OUTPUT_DIR.glob("Learning_Report_Cohort*.xlsx"))) != 1
                    )
                ):
                    skip_detail = _lms_skip_reason(zoom_output_paths)

                # LMS doesn't hand its resolved path back the way
                # process_zoom_report() does - known_output_path
                # already covers the common case (a Zoom file ran
                # first this batch); the fallback-to-one-existing-
                # file case inside process_lms_report() itself is
                # rare enough that re-deriving it here, only to
                # track which output this file's technology belongs
                # to, is cheap and safe (glob, not a write).
                output_path = known_output_path

                if succeeded and output_path is None:

                    existing = list(
                        OUTPUT_DIR.glob("Learning_Report_Cohort*.xlsx")
                    )

                    if len(existing) == 1:
                        output_path = existing[0]

            if (
                succeeded
                and output_path is not None
                and batch_run_file.detected_label
            ):
                technologies_by_output_path.setdefault(output_path, set()).add(
                    batch_run_file.detected_label
                )

                if batch_run_file.reporting_cycle_id is not None:
                    cycle_id_by_output_path[output_path] = (
                        batch_run_file.reporting_cycle_id
                    )

            if succeeded:

                Logger.success(
                    f"[{index}/{len(batch_files)}] "
                    f"{label(file_path)}: SUCCESS"
                )

                results.append({
                    "file": label(file_path),
                    "status": "success",
                    "detail": batch_run_file.detail
                })

            else:

                Logger.warning(
                    f"[{index}/{len(batch_files)}] "
                    f"{label(file_path)}: SKIPPED (see log above for reason)"
                )

                results.append({
                    "file": label(file_path),
                    "status": "skipped",
                    "detail": skip_detail
                })

                # Only finish here if run_reconciliation_and_report
                # never reached its own (richer) success path -
                # e.g. an unrecognized technology bailed out before
                # a reporting cycle even existed to record.
                if batch_run_file.status == "running":

                    write_path.finish_batch_run_file(
                        db_session,
                        batch_run_file,
                        status="skipped",
                        detail=skip_detail
                    )

        except FileSkipped as exc:

            Logger.warning(
                f"[{index}/{len(batch_files)}] {label(file_path)}: SKIPPED - {exc}"
            )

            results.append({
                "file": label(file_path),
                "status": "skipped",
                "detail": str(exc)
            })

            write_path.finish_batch_run_file(
                db_session, batch_run_file, status="skipped", detail=str(exc)
            )

        except Exception as exc:

            Logger.error(
                f"[{index}/{len(batch_files)}] "
                f"{label(file_path)}: FAILED - {exc}"
            )

            results.append({
                "file": label(file_path),
                "status": "failed",
                "detail": str(exc)
            })

            write_path.finish_batch_run_file(
                db_session, batch_run_file, status="failed", detail=str(exc)
            )

    # Drop any technology column this run had no file for at all,
    # from each output file this batch actually touched (see
    # ARCHITECTURE_CONTRACT.md's 2026-10 entry) - once per output
    # file, after every file in the batch has had its turn, never
    # mid-batch: trimming after the FIRST file would delete a column
    # a LATER file in the same batch still needs to write into.
    for output_path, technologies in technologies_by_output_path.items():

        # An LMS file sent to a chosen report usually comes alone -
        # trimming to "technologies in this batch" would then strip
        # every Zoom technology that month already has. Keep
        # everything the month has stored instead.
        if (
            lms_reporting_cycle_id is not None
            and cycle_id_by_output_path.get(output_path) == lms_reporting_cycle_id
        ):
            technologies = technologies | _stored_technologies(
                db_session, lms_reporting_cycle_id
            )

        try:

            workbook = load_workbook(output_path)

            for sheet_name in workbook.sheetnames:

                worksheet = workbook[sheet_name]

                if not CompanyReport.is_valid_company_sheet(worksheet):
                    continue

                CompanyReport.remove_technology_columns(worksheet, keep=technologies)
                CompanyReport.calculate_totals(worksheet)

            # Trimming shifted the Total Cohort Hours column left, and its
            # formulas still point at the old letters.
            if output_path in cycle_id_by_output_path:
                apply_cohort_hours(
                    workbook, db_session, cycle_id_by_output_path[output_path]
                )

            workbook.save(output_path)

        except PermissionError:

            Logger.error(
                f"Could not drop unused technology columns from "
                f"{output_path.name} - it looks like the file is open "
                f"in Excel. The attendance data already written is "
                f"correct; re-run this batch once the file is closed "
                f"to also drop the extra blank columns."
            )

    batch_status = (
        "completed"
        if all(r["status"] == "success" for r in results)
        else "completed_with_errors"
    )

    write_path.finish_batch_run(db_session, batch_run, status=batch_status)

    db_session.close()

    print_batch_summary(results)

    write_batch_log(folder, results)

    return results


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

    # Single-file runs get the same batch run history tracking
    # as --batch (a BatchRun of one), so DB history is complete
    # regardless of which mode was used to process a file.
    db_session = get_session()

    batch_run = write_path.start_batch_run(db_session, INPUT_DIR)

    batch_run_file = write_path.create_batch_run_file(
        db_session, batch_run, report_file.name, report_type
    )

    if report_type == "zoom":

        succeeded, _ = process_zoom_report(
            report_file, batch_run_file=batch_run_file, db_session=db_session
        )

    elif report_type == "lms":

        succeeded = process_lms_report(
            report_file, batch_run_file=batch_run_file, db_session=db_session
        )

    else:

        Logger.error(
            f"{report_file.name}: doesn't look like a Zoom report or "
            f"an LMS export - can't tell how to process it."
        )

        succeeded = False

    if batch_run_file.status == "running":

        write_path.finish_batch_run_file(
            db_session,
            batch_run_file,
            status="success" if succeeded else "skipped",
            detail=None if succeeded else "See log above for reason"
        )

    write_path.finish_batch_run(
        db_session,
        batch_run,
        status="completed" if succeeded else "completed_with_errors"
    )

    db_session.close()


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

    parser.add_argument(
        "--lms-report",
        metavar="FILENAME",
        help=(
            "With --batch: the report the batch's LMS file belongs to, "
            "by its filename in data/output - the command-line version "
            "of the Upload page's \"Report for LMS files\". Example: "
            "--lms-report Learning_Report_Cohort6_Phase2_November2026.xlsx"
        )
    )

    args = parser.parse_args()

    if args.lms_report and not args.batch:
        parser.error("--lms-report only works with --batch")

    if args.batch:
        try:
            lms_cycle_id = (
                _cycle_id_for_report(args.lms_report) if args.lms_report else None
            )
        except ValueError as exc:
            parser.error(str(exc))
        run_batch(args.batch, lms_reporting_cycle_id=lms_cycle_id)
    else:
        main()
