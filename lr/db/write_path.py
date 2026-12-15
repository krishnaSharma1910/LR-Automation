"""
=========================================================
Learning Report Automation

Module:
    write_path.py

Purpose:
    Persists attendance, reconciliation resolutions, and
    batch run history to the database as a side effect of
    processing a file - the write-side counterpart to
    lr/db/repository.py's read-path.

    AttendanceRecord.raw_minutes holds the true deduplicated-
    but-UNCAPPED total. The per-technology cap used to be
    applied early (right after deduplication, before
    reconciliation), which permanently destroyed the original
    duration before it was ever recorded anywhere - fixed by
    moving the cap to the point a report value is actually
    decided (CompanyReport.resolve_attendance, called from both
    the Excel write path and write_attendance() below). Calling
    resolve_attendance() here without a max_minutes argument is
    what makes it return the raw value instead of the capped
    one - see resolve_attendance()'s own docstring.

    Historical June/July/August records backfilled before this
    fix hold the capped value in raw_minutes, not the true raw
    total, which can't be reconstructed from the workbook cells
    alone (the original number was already overwritten by the
    cap when those workbooks were generated). Those rows are
    explicitly flagged raw_minutes_is_exact=False rather than
    silently treated as if they were accurate - see the
    raw_minutes_is_exact migration and lr/db/backfill.py.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from datetime import datetime, timezone

import pandas as pd
from sqlalchemy import select

from lr.core.logger import Logger
from lr.reports.company_report import CompanyReport, normalize_text
from lr.db.models import (
    BatchRun,
    BatchRunFile,
    ReportingCycle,
    Technology,
    TechnologyAlias,
    AttendanceRecord,
    AttendanceCorrection,
    UnmatchedAttendee,
    ReconciliationMapping,
    Participant,
)


# =========================================================
# Batch run history
# =========================================================

def start_batch_run(session, folder_path) -> BatchRun:

    batch_run = BatchRun(folder_path=str(folder_path), status="running")

    session.add(batch_run)
    session.commit()

    return batch_run


def finish_batch_run(session, batch_run: BatchRun, status: str) -> None:

    batch_run.completed_at = datetime.now(timezone.utc)
    batch_run.status = status

    session.commit()


def create_batch_run_file(
    session, batch_run: BatchRun, file_name: str, detected_type: str
) -> BatchRunFile:

    batch_run_file = BatchRunFile(
        batch_run_id=batch_run.id,
        file_name=file_name,
        detected_type=detected_type,
        status="running"
    )

    session.add(batch_run_file)
    session.commit()

    return batch_run_file


def finish_batch_run_file(
    session,
    batch_run_file: BatchRunFile,
    status: str,
    detail: str | None = None,
    reporting_cycle: ReportingCycle | None = None,
    technology: Technology | None = None,
    detected_label: str | None = None
) -> None:

    batch_run_file.status = status
    batch_run_file.detail = detail
    batch_run_file.reporting_cycle_id = (
        reporting_cycle.id if reporting_cycle else None
    )
    batch_run_file.technology_id = technology.id if technology else None
    batch_run_file.detected_label = detected_label

    session.commit()


# =========================================================
# Reporting cycle / technology resolution
# =========================================================

def get_or_create_reporting_cycle(
    session, cohort: str, phase: str, month: str, year: str
) -> tuple[ReportingCycle, bool]:
    """
    Returns (cycle, was_created). was_created matters beyond mere
    bookkeeping: it is the ONLY reliable way to tell "a genuinely
    new cycle, safe to capture a roster snapshot for" apart from
    "an existing cycle that happens to have zero snapshot rows" -
    which is exactly the situation every cycle that predates the
    roster-snapshot feature is in (June/July/August 2026 - see
    ROSTER_SNAPSHOTS.md ground rule 5). "Does this cycle have a
    snapshot yet" cannot distinguish those two cases; "was this
    row just inserted, right now, in this call" can. Callers that
    skip capturing a snapshot when was_created is False are what
    keeps a grandfathered cycle from ever getting one retroactively
    just because a later file happens to touch it again.

    Refuses a blank cohort, phase, month or year: a Zoom Topic that
    left the cohort out (November 2026's second Cyber Security
    session) used to create a separate blank-cohort cycle, and that
    file's attendance went into a report nobody was looking at.
    """

    missing = [
        name for name, value in
        (("cohort", cohort), ("phase", phase), ("month", month), ("year", year))
        if not str(value or "").strip()
    ]

    if missing:
        raise ValueError(
            f"Can't file attendance under a reporting cycle with no "
            f"{', '.join(missing)}."
        )

    cycle = session.execute(
        select(ReportingCycle).where(
            ReportingCycle.cohort == cohort,
            ReportingCycle.phase == phase,
            ReportingCycle.month == month,
            ReportingCycle.year == year,
        )
    ).scalar_one_or_none()

    if cycle is not None:
        return cycle, False

    cycle = ReportingCycle(
        cohort=cohort, phase=phase, month=month, year=year
    )

    session.add(cycle)
    session.commit()

    return cycle, True


def set_reporting_cycle_output_filename(
    session, cycle: ReportingCycle, output_filename: str
) -> None:
    """
    Keeps ReportingCycle.output_filename in sync with what
    generation actually just wrote (snapshot_report.
    generate_from_snapshot() as of Phase 5 cutover), every time a
    report is generated or added to.

    Before this, output_filename was only ever set once, by the
    one-time historical import in lr/db/backfill.py - a cycle
    the LIVE pipeline created for the first time (a genuinely
    new cohort/phase/month, never backfilled) kept it null
    forever, even though a real file existed on disk at the
    deterministic name LearningReport.build_output_filename()
    computed. That silently broke /reporting-cycles/{id}/download
    (and anything else that reads output_filename) for exactly
    the cycles someone would actually want to download right
    after processing them.
    """

    if cycle.output_filename != output_filename:

        cycle.output_filename = output_filename
        session.commit()


def build_technology_lookup(session) -> dict:
    """
    Returns {normalized_name_or_alias: Technology}, same shape
    as roster_sync.py's sync_technologies() lookup, so a run's
    detected technology name resolves to its own row. PLS and
    Role Model resolve independently since 2026-10 (see the note
    on Technology.name in lr/db/models.py) - this function needs
    no change for that; it only ever reflects whatever rows and
    aliases currently exist.
    """

    lookup = {}

    for technology in session.execute(select(Technology)).scalars():
        lookup[normalize_text(technology.name)] = technology

    for alias in session.execute(select(TechnologyAlias)).scalars():
        lookup[normalize_text(alias.alias_name)] = alias.technology

    return lookup


# =========================================================
# Attendance
# =========================================================

def write_attendance(
    session,
    participant_df,
    final_attendance_df,
    review_candidates_df,
    ignored_df,
    suggestions_df,
    technology_name: str,
    technology_lookup: dict,
    reporting_cycle: ReportingCycle,
    batch_run_file: BatchRunFile | None,
    session_date=None,
) -> int:
    """
    Writes one AttendanceRecord per active participant for
    this (technology, reporting_cycle, session_date), using the exact same
    per-participant decision (CompanyReport.resolve_attendance)
    that decides what gets written to the Excel cell - so the
    database can never disagree with the report it's backing.

    Upserts: a record already present for this
    (participant, technology, cycle) is updated in place rather
    than duplicated (the schema's unique constraint would
    reject a duplicate anyway). If it was last written by a
    DIFFERENT source file, that's the "technology lectures
    don't overlap within a cycle" assumption being violated -
    logged loudly rather than silently overwritten, but still
    allowed to proceed (blocking the run over it would be a
    bigger behavior change than this milestone should make).

    session_date separates two sessions of one technology in the
    same month (see AttendanceRecord.session_date); a re-run of
    the same session's file updates its own records. Undated
    records for this technology and cycle - written before
    sessions existed - are taken over by the first dated file
    rather than left beside it, so re-uploading an old month's
    file doesn't turn one session into two.
    """

    technology = technology_lookup.get(normalize_text(technology_name))

    if technology is None:
        Logger.warning(
            f"Database: no Technology row found for '{technology_name}' - "
            f"skipping attendance write (Excel report is unaffected)"
        )
        return 0

    if "participant_id" not in participant_df.columns:
        Logger.warning(
            "Database: participant_df has no participant_id column - "
            "skipping attendance write"
        )
        return 0

    participant_id_by_email = dict(
        zip(participant_df["email"], participant_df["participant_id"])
    )

    attendance_lookup = CompanyReport.build_attendance_lookup(
        final_attendance_df
    )
    review_lookup = CompanyReport.build_review_lookup(review_candidates_df)
    ignored_lookup = CompanyReport.build_ignored_lookup(ignored_df)
    corrected_lookup = CompanyReport.build_corrected_lookup(suggestions_df)

    this_session = {}
    undated = {}

    for record in session.execute(
        select(AttendanceRecord).where(
            AttendanceRecord.technology_id == technology.id,
            AttendanceRecord.reporting_cycle_id == reporting_cycle.id,
        )
    ).scalars():
        if record.session_date == session_date:
            this_session[record.participant_id] = record
        elif record.session_date is None:
            undated[record.participant_id] = record

    # Every undated record moves to this session - including ones
    # this run won't otherwise touch (a hand correction, someone no
    # longer on the roster). Left undated, they would show up as a
    # session of their own.
    if session_date is not None:
        for participant_id, record in undated.items():
            if participant_id not in this_session:
                record.session_date = session_date

    existing_by_participant = {**undated, **this_session}

    # A person's decision outranks re-reading the same file.
    corrected_record_ids = set(
        session.execute(
            select(AttendanceCorrection.attendance_record_id).where(
                AttendanceCorrection.technology_id == technology.id,
                AttendanceCorrection.reporting_cycle_id == reporting_cycle.id,
            )
        ).scalars()
    )

    written = 0
    overwritten_from_other_source = 0
    kept_corrections = 0

    for email, participant_id in participant_id_by_email.items():

        existing = existing_by_participant.get(participant_id)

        if existing is not None and existing.id in corrected_record_ids:
            kept_corrections += 1
            continue

        value, _ = CompanyReport.resolve_attendance(
            email, attendance_lookup, review_lookup, ignored_lookup
        )

        if value == "Ignored":
            raw_minutes, status = 0, "Ignored"
        elif value == "Review":
            raw_minutes, status = 0, "Review"
        else:
            raw_minutes = int(value)
            status = "Present" if raw_minutes > 0 else "Absent"

        record = existing_by_participant.get(participant_id)

        if record is None:

            record = AttendanceRecord(
                participant_id=participant_id,
                technology_id=technology.id,
                reporting_cycle_id=reporting_cycle.id,
                session_date=session_date,
            )

            session.add(record)

        elif (
            record.source_batch_run_file_id
            and batch_run_file
            and record.source_batch_run_file_id != batch_run_file.id
        ):

            overwritten_from_other_source += 1

        record.raw_minutes = raw_minutes
        record.raw_minutes_is_exact = True
        record.status = status
        record.is_corrected = email in corrected_lookup
        record.source_batch_run_file_id = (
            batch_run_file.id if batch_run_file else None
        )

        written += 1

    session.commit()

    Logger.success(
        f"Database: wrote {written} attendance record(s) for "
        f"{technology_name} / Cohort {reporting_cycle.cohort} Phase "
        f"{reporting_cycle.phase} {reporting_cycle.month} "
        f"{reporting_cycle.year}"
    )

    if overwritten_from_other_source:
        Logger.warning(
            f"Database: {overwritten_from_other_source} record(s) for "
            f"{technology_name} this cycle were previously written by a "
            f"DIFFERENT source file - technologies aren't expected to "
            f"repeat within a cycle, so this is worth a manual look."
        )

    if kept_corrections:
        Logger.warning(
            f"Database: kept {kept_corrections} hand-corrected {technology_name} "
            f"record(s) instead of overwriting them from this file. The report "
            f"file shows this file's values for those cells - Regenerate the "
            f"cycle to bring it in line."
        )

    return written


# =========================================================
# Unmatched attendees (the reconciliation review queue)
# =========================================================

def rejected_review_emails(
    session, reporting_cycle: ReportingCycle, technology_name: str
) -> set:
    """
    Attendees a reviewer already rejected for this cycle and
    subject. Reprocessing the file must not suggest them again -
    Pooja Kumari (an organiser) kept turning Pooja's September 2026
    LMS cell back into "Review" after being rejected.
    """

    technology = build_technology_lookup(session).get(normalize_text(technology_name))

    if technology is None:
        return set()

    return {
        email.strip().lower()
        for email in session.execute(
            select(UnmatchedAttendee.raw_email).where(
                UnmatchedAttendee.reporting_cycle_id == reporting_cycle.id,
                UnmatchedAttendee.technology_id == technology.id,
                UnmatchedAttendee.review_status == "rejected",
                # A Teams guest with no email has nothing to compare.
                UnmatchedAttendee.raw_email.is_not(None),
            )
        ).scalars()
    }


def write_unmatched_attendees(
    session,
    ignored_df,
    name_unmatched_df,
    name_suggestions_df,
    technology_name: str,
    technology_lookup: dict,
    reporting_cycle: ReportingCycle,
    batch_run_file: BatchRunFile | None,
    session_date=None,
) -> int:
    """
    Persists every attendee this run couldn't confidently
    attribute to a registered participant - previously these
    only ever showed up as an orange "Review" cell in Excel (or
    a console printout), with nothing queryable behind them.
    Backs the /reconciliation/pending API endpoint.

    Upserts on (reporting_cycle, technology, raw_email), the
    same pattern write_attendance() uses for AttendanceRecord,
    so rerunning the same file doesn't duplicate rows.
    """

    technology = technology_lookup.get(normalize_text(technology_name))

    if technology is None:
        return 0

    # Only the single best (highest-confidence) candidate per
    # attendee is persisted - name_suggestions_df lists up to
    # MAX_CANDIDATES_PER_ATTENDEE per attendee, already sorted
    # by confidence, matching what build_review_lookup() already
    # does for the Excel highlight.
    top_suggestion_by_email = {}

    if not name_suggestions_df.empty:

        top_suggestions = name_suggestions_df.drop_duplicates(
            subset="zoom_email", keep="first"
        )

        top_suggestion_by_email = {
            row["zoom_email"]: row
            for _, row in top_suggestions.iterrows()
        }

    participant_id_by_email = {
        participant.email: participant.id
        for participant in session.execute(select(Participant)).scalars()
    }

    # Per session, same as write_attendance(): undated rows (from
    # before sessions existed) move to the first dated file's session.
    this_session = {}
    undated = {}

    for record in session.execute(
        select(UnmatchedAttendee).where(
            UnmatchedAttendee.technology_id == technology.id,
            UnmatchedAttendee.reporting_cycle_id == reporting_cycle.id,
            # Email-less Teams guests: write_guest_attendees().
            UnmatchedAttendee.raw_email.is_not(None),
        )
    ).scalars():
        if record.session_date == session_date:
            this_session[record.raw_email] = record
        elif record.session_date is None:
            undated[record.raw_email] = record

    if session_date is not None:
        for email, record in undated.items():
            if email not in this_session:
                record.session_date = session_date

    existing_by_email = {**undated, **this_session}

    written = 0

    def clean(value, default=None):
        """
        SPOC-only rows in ignored_df carry just an "email"
        column (see the pd.concat in main.py) - every other
        field reads back as NaN, not simply missing. NaN is
        truthy in Python, so a plain `value or default` doesn't
        catch it, and NaN can't be stored in an Integer/String
        column either way.
        """

        return default if value is None or pd.isna(value) else value

    def upsert(email, name, minutes, classification, reason, suggestion_row):

        nonlocal written

        # Registered but never joined (0 minutes): kept for the
        # record, but not queued for review - approving it would
        # add nothing.
        if classification == "Needs Review" and not int(minutes):
            classification, reason = "Ignored", "Registered but did not join"
            suggestion_row = None

        suggested_participant_id = None
        suggested_confidence = None

        if suggestion_row is not None:

            suggested_participant_id = participant_id_by_email.get(
                suggestion_row["candidate_email"]
            )
            suggested_confidence = round(suggestion_row["confidence"])

        record = existing_by_email.get(email)

        if record is None:
            record = UnmatchedAttendee(
                reporting_cycle_id=reporting_cycle.id,
                technology_id=technology.id,
                session_date=session_date,
                raw_email=email,
            )
            session.add(record)

        record.raw_name = name
        record.attendance_minutes = int(minutes)
        record.classification = classification
        record.reason = reason
        record.suggested_participant_id = suggested_participant_id
        record.suggested_confidence = suggested_confidence
        record.source_batch_run_file_id = (
            batch_run_file.id if batch_run_file else None
        )

        written += 1

    if not ignored_df.empty and "email" in ignored_df.columns:

        for _, row in ignored_df.iterrows():

            upsert(
                row["email"],
                clean(row.get("User Name (Original Name)")),
                clean(row.get("attendance_minutes"), 0),
                "Ignored",
                clean(row.get("reason")),
                None,
            )

    if not name_unmatched_df.empty and "email" in name_unmatched_df.columns:

        for _, row in name_unmatched_df.iterrows():

            upsert(
                row["email"],
                clean(row.get("User Name (Original Name)")),
                clean(row.get("attendance_minutes"), 0),
                "Needs Review",
                clean(row.get("reason")),
                None,
            )

    for email, suggestion_row in top_suggestion_by_email.items():

        upsert(
            email,
            suggestion_row["zoom_name"],
            suggestion_row["attendance_minutes"],
            "Needs Review",
            "Name/username similarity match found",
            suggestion_row,
        )

    session.commit()

    if written:
        Logger.success(
            f"Database: wrote {written} unmatched attendee record(s) for "
            f"{technology_name} / Cohort {reporting_cycle.cohort} Phase "
            f"{reporting_cycle.phase} {reporting_cycle.month} "
            f"{reporting_cycle.year}"
        )

    return written


def close_left_out_attendees(
    session,
    left_out: dict,
    technology_name: str,
    technology_lookup: dict,
    reporting_cycle: ReportingCycle,
    session_date,
) -> int:
    """
    Pending queue rows, for this session, of attendees this run left
    out ({email: reason} - Foundation staff, the session's trainers).
    A session processed before a trainer was set, or before the staff
    rule applied, queued them; they are closed now as rejected, with
    the reason, rather than left for someone to reject by hand.
    Rows someone already decided are not touched.
    """

    technology = technology_lookup.get(normalize_text(technology_name))

    if technology is None or not left_out:
        return 0

    rows = session.execute(
        select(UnmatchedAttendee).where(
            UnmatchedAttendee.technology_id == technology.id,
            UnmatchedAttendee.reporting_cycle_id == reporting_cycle.id,
            UnmatchedAttendee.session_date == session_date,
            UnmatchedAttendee.review_status == "pending",
            UnmatchedAttendee.raw_email.in_(list(left_out)),
        )
    ).scalars().all()

    now = datetime.now(timezone.utc)

    for row in rows:
        row.review_status = "rejected"
        row.reviewed_by = "auto: left out"
        row.reason = left_out[row.raw_email]
        row.resolved_at = now

    session.commit()

    if rows:
        Logger.success(
            f"Database: closed {len(rows)} queued attendee(s) now left out "
            f"(staff or trainers) for {technology_name}"
        )

    return len(rows)


GUEST_REASON = "No email (Teams guest)"


def write_guest_attendees(
    session,
    guests: list[dict],
    technology_name: str,
    technology_lookup: dict,
    reporting_cycle: ReportingCycle,
    batch_run_file: BatchRunFile | None,
    session_date,
) -> int:
    """
    Queues Teams guests who joined with no email address - one
    UnmatchedAttendee per Teams identity per session, raw_email null.
    guests are dicts with identity_id, name and minutes, already
    narrowed to people who attended (zero-minute guests are only
    counted - see teams_attendance_service).

    Upserts on (cycle, technology, session, identity), so adding the
    same session's attendance again updates minutes rather than
    adding rows, and never changes a review decision already made.
    Approving one credits this session only
    (reconciliation_service.approve_guest).
    """

    technology = technology_lookup.get(normalize_text(technology_name))

    if technology is None or not guests:
        return 0

    existing = {
        record.raw_identity_id: record
        for record in session.execute(
            select(UnmatchedAttendee).where(
                UnmatchedAttendee.technology_id == technology.id,
                UnmatchedAttendee.reporting_cycle_id == reporting_cycle.id,
                UnmatchedAttendee.session_date == session_date,
                UnmatchedAttendee.raw_email.is_(None),
            )
        ).scalars()
    }

    for guest in guests:

        record = existing.get(guest["identity_id"])

        if record is None:
            record = UnmatchedAttendee(
                reporting_cycle_id=reporting_cycle.id,
                technology_id=technology.id,
                session_date=session_date,
                raw_email=None,
                raw_identity_id=guest["identity_id"],
            )
            session.add(record)
            existing[guest["identity_id"]] = record

        record.raw_name = guest.get("name") or None
        record.attendance_minutes = int(guest["minutes"])
        record.classification = "Needs Review"
        record.reason = GUEST_REASON
        record.source_batch_run_file_id = (
            batch_run_file.id if batch_run_file else None
        )

    session.commit()

    Logger.success(
        f"Database: queued {len(guests)} Teams guest(s) with no email for "
        f"{technology_name} / Cohort {reporting_cycle.cohort} Phase "
        f"{reporting_cycle.phase} {reporting_cycle.month} {reporting_cycle.year}"
    )

    return len(guests)


# =========================================================
# Reconciliation
# =========================================================

def promote_reconciliation_suggestions(
    session, suggestions_df, approved_by: str
) -> int:
    """
    Persists EmailReconciliation's auto-applied username-match
    suggestions as durable ReconciliationMapping rows, so future
    cycles resolve the same typo/alias immediately via the
    "previously reconciled" fast path instead of re-deriving it
    from scratch every run.

    Deliberately NOT used for NameReconciliation's fuzzy,
    suggest-only leads - those are never auto-applied to
    attendance, so they must never be promoted to an
    auto-applying mapping either.
    """

    if suggestions_df.empty:
        return 0

    promoted = 0

    normalized_rows = [
        (
            str(row["zoom_email"]).strip().lower(),
            str(row["registered_email"]).strip().lower(),
            row,
        )
        for _, row in suggestions_df.iterrows()
    ]

    zoom_emails = {zoom_email for zoom_email, _, _ in normalized_rows}
    registered_emails = {
        registered_email for _, registered_email, _ in normalized_rows
    }

    already_known_emails = set(
        session.execute(
            select(ReconciliationMapping.source_email).where(
                ReconciliationMapping.source_email.in_(zoom_emails)
            )
        ).scalars()
    )

    # A comprehension, not dict(result): a SQLAlchemy Result has a
    # .keys() method, so dict() treats it as a mapping and fails
    # with "'ChunkedIteratorResult' object is not subscriptable".
    # That failure was swallowed by the pipeline's old catch-all
    # (F3 in REVIEW_2026-09.md) from 2026-09-21 until this fix.
    participant_id_by_email = {
        email: participant_id
        for email, participant_id in session.execute(
            select(Participant.email, Participant.id).where(
                Participant.email.in_(registered_emails)
            )
        )
    }

    # Mirrors the old row-by-row loop's incidental behavior: SQLAlchemy's
    # autoflush meant a same-batch duplicate zoom_email would see its
    # sibling row's pending add via the next SELECT and get skipped as
    # "already known". Batching the SELECTs up front loses that autoflush
    # side effect, so it's reproduced explicitly here - without it, two
    # rows sharing a zoom_email would both attempt an insert and the
    # second would violate source_email's unique constraint.
    seen_zoom_emails = set()

    for zoom_email, registered_email, row in normalized_rows:

        if zoom_email in already_known_emails or zoom_email in seen_zoom_emails:
            continue

        participant_id = participant_id_by_email.get(registered_email)

        if participant_id is None:
            continue

        session.add(
            ReconciliationMapping(
                source_email=zoom_email,
                registered_participant_id=participant_id,
                reason=row.get("reason", "Username match"),
                confidence=int(row.get("confidence", 100)),
                approved_by=approved_by,
                approved_at=datetime.now(timezone.utc),
                active=True
            )
        )

        seen_zoom_emails.add(zoom_email)
        promoted += 1

    if promoted:
        session.commit()
        Logger.success(
            f"Database: promoted {promoted} new reconciliation mapping(s)"
        )

    return promoted
