from pathlib import Path
from datetime import datetime, timezone

from sqlalchemy import select, func
from sqlalchemy.orm import Session, aliased

from config.settings import OUTPUT_DIR
from lr.core.logger import Logger
from lr.reports.company_report import CompanyReport
from lr.exporters.learning_report import LearningReport
from lr.db.models import (
    ReconciliationMapping,
    Participant,
    Company,
    UnmatchedAttendee,
    AttendanceRecord,
    Technology,
    ReportingCycle,
    ReportingCycleParticipant,
)


def list_mappings(
    db: Session, page: int, page_size: int, active: bool | None = None
):

    query = select(ReconciliationMapping, Participant).join(
        Participant,
        ReconciliationMapping.registered_participant_id == Participant.id,
    )

    if active is not None:
        query = query.where(ReconciliationMapping.active == active)

    total = db.execute(
        select(func.count()).select_from(query.subquery())
    ).scalar_one()

    rows = db.execute(
        query.order_by(ReconciliationMapping.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    items = [_mapping_dict(mapping, participant) for mapping, participant in rows]

    return items, total


class DuplicateMappingError(Exception):
    pass


class ParticipantNotFoundError(Exception):
    pass


class UnmatchedAttendeeNotFoundError(Exception):
    pass


class InvalidReviewTransitionError(Exception):
    pass


def approve_mapping(
    db: Session,
    source_email: str,
    registered_participant_id: int,
    reason: str | None,
    approved_by: str,
) -> dict:
    """
    The API-facing equivalent of what
    lr/db/write_path.py's promote_reconciliation_suggestions()
    does automatically for high-confidence matches - this is
    for the human-in-the-loop case: a name-based (low-
    confidence, never auto-applied) lead a person has reviewed
    and confirmed.

    Approving is idempotent for the SAME participant - clicking
    Approve again (e.g. because a previous approval never made
    it back to the review queue - see resolve_unmatched_for_email
    below, which is exactly the gap that caused that) reuses the
    existing mapping and retries resolving any outstanding
    UnmatchedAttendee rows, instead of failing with "already
    mapped". Only a genuine conflict - this source_email already
    tied to a DIFFERENT participant - is still an error.

    Also backfills every still-unresolved UnmatchedAttendee row
    for this source_email onto an AttendanceRecord for the approved
    participant, and patches the already-generated report file(s)
    for those cycles in place - see resolve_unmatched_for_email().
    Without this, the approval only affected FUTURE pipeline runs
    (via the ReconciliationMapping fast path); the cycle(s) where
    this person actually showed up unmatched would stay wrong in
    both the database and any report already downloaded.
    """

    source_email = source_email.strip().lower()

    participant = db.get(Participant, registered_participant_id)

    if participant is None:
        raise ParticipantNotFoundError(
            f"No participant with id {registered_participant_id}"
        )

    existing = db.execute(
        select(ReconciliationMapping).where(
            ReconciliationMapping.source_email == source_email
        )
    ).scalar_one_or_none()

    if existing is not None and existing.registered_participant_id != participant.id:
        raise DuplicateMappingError(
            f"{source_email} is already mapped to a different participant "
            f"(id {existing.registered_participant_id})"
        )

    if existing is not None:
        mapping = existing
    else:
        mapping = ReconciliationMapping(
            source_email=source_email,
            registered_participant_id=participant.id,
            reason=reason or "Approved via API",
            approved_by=approved_by,
            approved_at=datetime.now(timezone.utc),
            active=True,
        )
        db.add(mapping)

    db.commit()
    db.refresh(mapping)

    resolved_count, excel_warnings = resolve_unmatched_for_email(
        db, source_email, participant
    )

    result = _mapping_dict(mapping, participant)
    result["resolved_unmatched_count"] = resolved_count
    result["excel_update_warnings"] = excel_warnings

    return result


def resolve_unmatched_for_email(
    db: Session, source_email: str, participant: Participant
) -> tuple[int, list[str]]:
    """
    Finds every UnmatchedAttendee row for this source_email that
    hasn't already been resolved, and for each one: writes/updates
    the AttendanceRecord it should always have had (participant,
    technology, cycle), marks the row resolved so it drops out of
    /reconciliation/pending, and tries to patch the matching cell
    in that cycle's already-generated report file.

    A single approval can cover several rows at once - the same
    person can show up unmatched under one source_email across
    multiple technologies/cycles, and approving once should fix
    all of them, not just whichever row the user happened to
    click Approve on.

    The Excel patch is best-effort: a missing report, a missing
    sheet/column, or the file being open in Excel doesn't fail
    the approval (the database is already correct at that point)
    - it's collected as a warning so the caller can tell the user
    the report itself still needs a manual refresh.
    """

    # Only rows still "pending" are swept up here - a row someone
    # explicitly rejected stays rejected even if this same email
    # gets approved elsewhere; overriding an explicit human
    # decision without them touching that row directly would be
    # surprising. Reset it to pending first (see reset_unmatched)
    # to let it be picked up.
    rows = db.execute(
        select(UnmatchedAttendee).where(
            UnmatchedAttendee.raw_email == source_email,
            UnmatchedAttendee.review_status == "pending",
        )
    ).scalars().all()

    if not rows:
        return 0, []

    now = datetime.now(timezone.utc)
    warnings: list[str] = []

    for row in rows:

        technology = db.get(Technology, row.technology_id)
        cycle = db.get(ReportingCycle, row.reporting_cycle_id)

        record = db.execute(
            select(AttendanceRecord).where(
                AttendanceRecord.participant_id == participant.id,
                AttendanceRecord.technology_id == row.technology_id,
                AttendanceRecord.reporting_cycle_id == row.reporting_cycle_id,
            )
        ).scalar_one_or_none()

        if record is None:
            record = AttendanceRecord(
                participant_id=participant.id,
                technology_id=row.technology_id,
                reporting_cycle_id=row.reporting_cycle_id,
            )
            db.add(record)

        # Someone can attend part of a session on their registered
        # email and part on this one - add, don't replace. Review /
        # Ignored placeholders hold no real minutes.
        already = (record.raw_minutes or 0) if record.status in ("Present", "Absent") else 0
        minutes = already + row.attendance_minutes

        record.raw_minutes = minutes
        record.raw_minutes_is_exact = True
        record.status = "Present" if minutes > 0 else "Absent"
        record.is_corrected = True
        record.source_batch_run_file_id = row.source_batch_run_file_id

        row.resolved_participant_id = participant.id
        row.resolved_at = now
        row.review_status = "approved"

        warning = _patch_report_cell(db, participant, technology, cycle, minutes)

        if warning:
            warnings.append(warning)

    db.commit()

    Logger.success(
        f"Reconciliation: resolved {len(rows)} unmatched attendee "
        f"record(s) for {source_email} -> participant {participant.id}"
    )

    return len(rows), warnings


def _patch_report_cell(
    db: Session,
    participant: Participant,
    technology: Technology | None,
    cycle: ReportingCycle | None,
    minutes: int,
) -> str | None:
    """
    Best-effort patch of the one cell this resolution affects in
    the already-generated report file for `cycle`, so a report
    someone downloads after an approval matches the database
    instead of still showing the old unmatched/blank state.
    Returns a human-readable warning string on any failure, or
    None on success (including "nothing to patch yet").

    Looks up BOTH the worksheet and the email to search for via
    this cycle's frozen ReportingCycleParticipant snapshot when
    one exists, not the participant's current live company/email -
    a company change or email correction made after this cycle's
    snapshot froze must never change which worksheet or row an
    already-generated report for that cycle gets patched into.
    Falls back to the live values for a cycle with no snapshot at
    all (the grandfathered pre-feature cycles - see
    ROSTER_SNAPSHOTS.md). See also
    lr/db/roster_snapshot.py:resolve_patch_email(), a smaller
    single-purpose version of this same email lookup used
    elsewhere; inlined here instead since this function also needs
    the snapshot row's company_id and fetching it twice would mean
    a redundant query.
    """

    if technology is None or cycle is None or not cycle.output_filename:
        return None

    output_path = (OUTPUT_DIR / cycle.output_filename).resolve()

    if OUTPUT_DIR.resolve() not in output_path.parents or not output_path.is_file():
        return None

    snapshot_row = None

    if cycle.snapshot_status == "frozen":

        # Scoped to the CURRENT version specifically - not just
        # "any row for this participant in this cycle", since an
        # invalidated version's rows are still sitting in this same
        # table (see ROSTER_SNAPSHOTS.md's reset/replace design) and
        # a participant could in principle appear in more than one
        # version.
        snapshot_row = db.execute(
            select(ReportingCycleParticipant).where(
                ReportingCycleParticipant.reporting_cycle_id == cycle.id,
                ReportingCycleParticipant.participant_id == participant.id,
                ReportingCycleParticipant.snapshot_version == cycle.latest_snapshot_version,
            )
        ).scalar_one_or_none()

    company_id = snapshot_row.company_id if snapshot_row else participant.company_id
    company = db.get(Company, company_id)

    if company is None:
        return None

    participant_email = snapshot_row.email if snapshot_row else participant.email

    try:

        LearningReport.patch_participant_cell(
            output_path=output_path,
            worksheet_name=company.worksheet_name,
            participant_email=participant_email,
            technology_name=technology.name,
            minutes=minutes,
            max_minutes=technology.max_minutes,
        )

    except PermissionError:

        return (
            f"{cycle.output_filename}: couldn't update - the file looks "
            f"open in Excel. Close it and re-approve, or edit the cell "
            f"by hand."
        )

    except (KeyError, ValueError) as exc:

        Logger.warning(f"Reconciliation: report patch skipped - {exc}")

        return f"{cycle.output_filename}: couldn't update - {exc}"

    return None


def reject_unmatched(
    db: Session, row_id: int, reviewed_by: str, reason: str | None = None
) -> dict:
    """
    Records that a human looked at this attendee and confirmed
    they should NOT be linked to any registered participant -
    without this, a genuinely unmatched attendee (a guest, a
    company POC who isn't on the roster, a one-off typo nobody
    can resolve) had no way to leave the review queue and would
    sit there indefinitely. No attendance is written and no
    report is touched - there's nothing to attribute this
    attendance to.

    Only valid from "pending" - an already-approved row has real
    side effects (an AttendanceRecord, a patched report cell)
    that rejecting it wouldn't undo, so it must be reset first
    (see reset_unmatched) to make that explicit rather than
    silently discarding them.
    """

    row = db.get(UnmatchedAttendee, row_id)

    if row is None:
        raise UnmatchedAttendeeNotFoundError(
            f"No unmatched attendee with id {row_id}"
        )

    if row.review_status != "pending":
        raise InvalidReviewTransitionError(
            f"Can't reject - this row is already '{row.review_status}'. "
            f"Reset it to pending first."
        )

    row.review_status = "rejected"
    row.reviewed_by = reviewed_by
    row.resolved_at = datetime.now(timezone.utc)

    if reason:
        row.reason = reason

    db.commit()
    db.refresh(row)

    Logger.success(
        f"Reconciliation: rejected unmatched attendee {row.raw_email} "
        f"(id {row.id}) by {reviewed_by}"
    )

    return _unmatched_row_dict(db, row)


def reset_unmatched(db: Session, row_id: int, reviewed_by: str) -> dict:
    """
    Undoes an approve or reject, putting a row back to "pending"
    so it can be reviewed again - the correction path for a
    mistaken decision.

    Resetting a REJECTED row is fully lossless (rejecting never
    had a side effect to begin with). Resetting an APPROVED row
    is not: the AttendanceRecord it wrote and any report cell it
    patched are deliberately left as-is (silently reversing a
    database write and an Excel edit from here would be far
    riskier than leaving them and letting a human re-approve, or
    fix the attendance value directly, if this was truly a
    mistake) - the caller gets a warning back so this isn't
    silent.
    """

    row = db.get(UnmatchedAttendee, row_id)

    if row is None:
        raise UnmatchedAttendeeNotFoundError(
            f"No unmatched attendee with id {row_id}"
        )

    if row.review_status == "pending":
        raise InvalidReviewTransitionError("This row is already pending")

    was_approved = row.review_status == "approved"

    row.review_status = "pending"
    row.reviewed_by = reviewed_by
    row.resolved_participant_id = None
    row.resolved_at = None

    db.commit()
    db.refresh(row)

    Logger.success(
        f"Reconciliation: reset unmatched attendee {row.raw_email} "
        f"(id {row.id}) to pending by {reviewed_by}"
    )

    result = _unmatched_row_dict(db, row)

    result["warning"] = (
        "This person's attendance record and any report cell from the "
        "earlier approval were NOT reverted - only the review status "
        "changed. Fix the attendance value directly if it's wrong."
        if was_approved else None
    )

    return result


def _unmatched_row_dict(db: Session, row: UnmatchedAttendee) -> dict:

    technology = db.get(Technology, row.technology_id)
    cycle = db.get(ReportingCycle, row.reporting_cycle_id)

    return {
        "id": row.id,
        "raw_email": row.raw_email,
        "raw_name": row.raw_name,
        "attendance_minutes": row.attendance_minutes,
        "classification": row.classification,
        "reason": row.reason,
        "technology_id": technology.id,
        "technology_name": technology.name,
        "reporting_cycle_id": cycle.id,
        "cohort": cycle.cohort,
        "phase": cycle.phase,
        "month": cycle.month,
        "year": cycle.year,
        "review_status": row.review_status,
        "reviewed_by": row.reviewed_by,
        "resolved_at": row.resolved_at,
        "updated_at": row.updated_at,
    }


def list_pending(
    db: Session,
    page: int,
    page_size: int,
    classification: str | None = None,
    reporting_cycle_id: int | None = None,
    technology_id: int | None = None,
    has_suggestion: bool | None = None,
    review_status: str | None = None,
):
    """
    The reconciliation review queue - every attendee this run
    couldn't confidently attribute to a registered participant,
    with NameReconciliation's best candidate (if any) attached.
    See UnmatchedAttendee in lr/db/models.py.

    `review_status` selects which bucket this returns: "pending"
    (the default, matching every existing caller - the dashboard
    and the reconciliation page's default view) is the actual
    queue, still needing a decision. "approved" is everything a
    human has confirmed via /mappings/approve; "rejected" is
    everything confirmed as NOT a match via /pending/{id}/reject.
    """

    review_status = review_status or "pending"

    Suggested = aliased(Participant)
    Resolved = aliased(Participant)

    query = (
        select(UnmatchedAttendee, Technology, ReportingCycle, Suggested, Resolved, ReconciliationMapping)
        .join(Technology, UnmatchedAttendee.technology_id == Technology.id)
        .join(
            ReportingCycle,
            UnmatchedAttendee.reporting_cycle_id == ReportingCycle.id,
        )
        .outerjoin(
            Suggested,
            UnmatchedAttendee.suggested_participant_id == Suggested.id,
        )
        .outerjoin(
            Resolved,
            UnmatchedAttendee.resolved_participant_id == Resolved.id,
        )
        .outerjoin(
            ReconciliationMapping,
            func.lower(ReconciliationMapping.source_email)
            == func.lower(UnmatchedAttendee.raw_email),
        )
        .where(UnmatchedAttendee.review_status == review_status)
    )

    if classification is not None:
        query = query.where(UnmatchedAttendee.classification == classification)

    if reporting_cycle_id is not None:
        query = query.where(
            UnmatchedAttendee.reporting_cycle_id == reporting_cycle_id
        )

    if technology_id is not None:
        query = query.where(UnmatchedAttendee.technology_id == technology_id)

    if has_suggestion is not None:

        condition = UnmatchedAttendee.suggested_participant_id.isnot(None)

        query = query.where(condition if has_suggestion else ~condition)

    total = db.execute(
        select(func.count()).select_from(query.subquery())
    ).scalar_one()

    rows = db.execute(
        query.order_by(UnmatchedAttendee.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    items = [
        {
            "id": record.id,
            "raw_email": record.raw_email,
            "raw_name": record.raw_name,
            "attendance_minutes": record.attendance_minutes,
            "classification": record.classification,
            "reason": record.reason,
            "technology_id": technology.id,
            "technology_name": technology.name,
            "reporting_cycle_id": cycle.id,
            "cohort": cycle.cohort,
            "phase": cycle.phase,
            "month": cycle.month,
            "year": cycle.year,
            "suggested_participant_id": record.suggested_participant_id,
            "suggested_participant_name": (
                suggested.name if suggested else None
            ),
            "suggested_participant_email": (
                suggested.email if suggested else None
            ),
            "suggested_confidence": record.suggested_confidence,
            "review_status": record.review_status,
            "resolved_participant_id": record.resolved_participant_id,
            "resolved_participant_name": (
                resolved_participant.name if resolved_participant else None
            ),
            "resolved_participant_email": (
                resolved_participant.email if resolved_participant else None
            ),
            "resolved_at": record.resolved_at,
            "approved_by": mapping.approved_by if mapping else None,
            "reviewed_by": record.reviewed_by,
            "updated_at": record.updated_at,
        }
        for record, technology, cycle, suggested, resolved_participant, mapping in rows
    ]

    return items, total


def _mapping_dict(mapping: ReconciliationMapping, participant: Participant) -> dict:

    return {
        "id": mapping.id,
        "source_email": mapping.source_email,
        "registered_participant_id": mapping.registered_participant_id,
        "registered_participant_name": participant.name,
        "registered_participant_email": participant.email,
        "reason": mapping.reason,
        "confidence": mapping.confidence,
        "approved_by": mapping.approved_by,
        "approved_at": mapping.approved_at,
        "active": mapping.active,
    }
