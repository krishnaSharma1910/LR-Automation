"""
=========================================================
Learning Report Automation

Module:
    models.py

Purpose:
    ORM schema for the database-backed pipeline (Phase 1).

    This replaces Participant_Master / Reconciliation_Master
    as the system of record, while the pipeline keeps
    generating the same 25-worksheet Excel workbook as the
    stakeholder deliverable - the database feeds report
    generation, it doesn't replace the report format.

    Design notes on choices that aren't self-evident from
    the columns alone:

    - AttendanceRecord.raw_minutes stores the deduplicated
      but UNCAPPED total. The per-technology minute cap
      (Technology.max_minutes) is applied at report-
      generation time, same as today's apply_rules() step.
      If a cap policy ever changes, historical records don't
      need to be rewritten - regenerating a report just
      produces a different total.

    - Exactly one AttendanceRecord can exist per
      (participant, technology, reporting_cycle) - enforced
      by a real unique constraint, not just pipeline
      convention. This encodes a real scheduling fact: a
      technology is only ever delivered once within a given
      cohort/phase/month cycle, so lecture sessions of the
      same technology never overlap within a cycle. Today's
      Excel pipeline enforces this only by accident (a second
      write silently overwrites the first); here a conflicting
      write is a constraint violation the ingestion layer has
      to explicitly resolve (see source_batch_run_file_id),
      not something that can happen silently.

    - UnmatchedAttendee is deliberately a separate table from
      AttendanceRecord rather than a status on it - a
      registered participant with a minutes value and an
      observed email with no matching participant yet are two
      different concepts, and merging them would lose the
      Ignored / Needs Review / SPOC classification that only
      ever applies to the unmatched side.

    - ReconciliationMapping replaces Reconciliation_Master.xlsx
      as a durable, global, timestamped mapping: once a row is
      approved here it applies to every future cycle
      automatically, same as today, just with an audit trail
      (approved_by/approved_at) instead of a silently-edited
      spreadsheet row.

    - ParticipantAuditLog is an append-only change log, not
      full temporal versioning (e.g. SCD2). That's sufficient
      because the deliverable is a frozen monthly snapshot -
      nothing today needs to regenerate a past month's report
      using the roster exactly as it stood back then. Revisit
      this only if that requirement shows up later.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from lr.db.base import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(primary_key=True)

    # Canonical company name, matched against Zoom/LMS "Batch
    # Name" text and the roster - same role config/
    # company_sheet_mapping.py's dict keys play today.
    name: Mapped[str] = mapped_column(String(255), unique=True)

    # Target worksheet name in Company_Layout_Template.xlsx -
    # kept separate from name because worksheet names are
    # truncated/shortened versions of the real company name
    # (Excel's 31-character sheet-name limit), same role
    # config/company_sheet_mapping.py's dict values play today.
    worksheet_name: Mapped[str] = mapped_column(String(31))

    active: Mapped[bool] = mapped_column(Boolean, default=True)

    participants: Mapped[list["Participant"]] = relationship(
        back_populates="company"
    )


class Technology(Base):
    __tablename__ = "technologies"

    id: Mapped[int] = mapped_column(primary_key=True)

    # Canonical name used for storage/reporting (e.g. "PLS").
    # "Role Model" is recorded as an alias below - NOT because
    # it's an old name PLS replaced, but because PLS and Role
    # Model are two distinct sessions that share one report
    # column: only one of them is ever delivered in a given
    # month, and whichever one it was fills that slot that
    # cycle. "PLS" was picked as the stored name arbitrarily
    # (it matches current Zoom topic wording); it does not mean
    # Role Model sessions have stopped happening.
    name: Mapped[str] = mapped_column(String(100), unique=True)

    # None = uncapped (e.g. LMS today has max_minutes=None in
    # config/rules.py).
    max_minutes: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )

    aliases: Mapped[list["TechnologyAlias"]] = relationship(
        back_populates="technology"
    )


class TechnologyAlias(Base):
    """
    An alternate name a technology is also known by. Today
    this is only "Role Model" for "PLS" - two session topics
    that share a single report column because only one of them
    is ever scheduled in a given month (see the note on
    Technology.name). Used when generating output, to resolve
    either name to the same column regardless of which one this
    month's session was actually called. Purely an output-
    generation concern - nothing else in the schema needs to
    know about aliases.
    """

    __tablename__ = "technology_aliases"

    id: Mapped[int] = mapped_column(primary_key=True)

    technology_id: Mapped[int] = mapped_column(
        ForeignKey("technologies.id"), index=True
    )

    alias_name: Mapped[str] = mapped_column(String(100), unique=True)

    technology: Mapped["Technology"] = relationship(
        back_populates="aliases"
    )


class Participant(Base):
    __tablename__ = "participants"

    id: Mapped[int] = mapped_column(primary_key=True)

    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id"), index=True
    )

    name: Mapped[str] = mapped_column(String(255))

    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)

    # Company point of contact - attends sessions but must
    # never count toward attendance tallies (see
    # AttendanceRecord.status "Ignored" applied unconditionally
    # for SPOC participants at report-generation time).
    is_spoc: Mapped[bool] = mapped_column(Boolean, default=False)

    # False once someone drops out of the program. Kept as a
    # flag rather than deleting the row - their historical
    # AttendanceRecords must stay intact and attributable, and
    # a hard delete would either orphan those records or be
    # blocked by the foreign key, forcing an explicit decision
    # instead of silent data loss either way. Roster syncs going
    # forward set this to False for anyone missing from a fresh
    # import instead of removing them; current-cycle report
    # generation should only consider active=True participants.
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    # Which phase(s) of the program this specific person has
    # been enrolled in (e.g. "Phase 2" vs "Phase 1+2" - this
    # varies per participant even within the same company, so
    # it's a roster attribute, not something derived from a
    # report's own cohort/phase metadata). Sourced from roster
    # upload going forward; backfilled once from the existing
    # June/July/August workbooks.
    program_phase: Mapped[str | None] = mapped_column(
        String(50), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    company: Mapped["Company"] = relationship(back_populates="participants")

    audit_log: Mapped[list["ParticipantAuditLog"]] = relationship(
        back_populates="participant"
    )


class ParticipantAuditLog(Base):
    __tablename__ = "participant_audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)

    participant_id: Mapped[int] = mapped_column(
        ForeignKey("participants.id"), index=True
    )

    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )

    # Who/what made the change - a person's name/email for a
    # manual edit, or a fixed label like "roster_upload" for an
    # automated ingestion.
    changed_by: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )

    field: Mapped[str] = mapped_column(String(100))
    old_value: Mapped[str | None] = mapped_column(String(500), nullable=True)
    new_value: Mapped[str | None] = mapped_column(String(500), nullable=True)

    source: Mapped[str] = mapped_column(String(100))

    participant: Mapped["Participant"] = relationship(
        back_populates="audit_log"
    )


class ReportingCycle(Base):
    """
    One cohort/phase/month/year cycle - corresponds 1:1 to a
    generated output workbook
    (Learning_Report_Cohort{cohort}_Phase{phase}_{month}{year}.xlsx).
    """

    __tablename__ = "reporting_cycles"
    __table_args__ = (
        UniqueConstraint(
            "cohort", "phase", "month", "year",
            name="uq_reporting_cycle"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    cohort: Mapped[str] = mapped_column(String(50))
    phase: Mapped[str] = mapped_column(String(50))
    month: Mapped[str] = mapped_column(String(50))
    year: Mapped[str] = mapped_column(String(10))

    # Informational only - the filename the pipeline last
    # generated for this cycle.
    output_filename: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )


class ReportingCycleParticipant(Base):
    """
    A cycle's frozen roster snapshot - one row per participant
    who was active and non-SPOC the first time any file was
    processed for this reporting_cycle_id (see
    lr/db/roster_snapshot.py:capture_snapshot). See
    ROSTER_SNAPSHOTS.md for the full design rationale.

    Fields are deliberately denormalized (name/email/company_id/
    company_name/program_phase) rather than a live join to
    Participant - captured as they were AT SNAPSHOT TIME. A
    later edit to that participant's record (name, email,
    company, even deactivation) must never silently rewrite a
    past cycle's history; only a fresh capture_snapshot() call
    for a NEW cycle sees the updated Participant row. This table
    is written once per cycle and, other than an explicit
    Regenerate, never updated again - there is deliberately no
    updated_at column, since the row is never expected to change
    after creation.
    """

    __tablename__ = "reporting_cycle_participants"
    __table_args__ = (
        UniqueConstraint(
            "reporting_cycle_id", "participant_id",
            name="uq_reporting_cycle_participant"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    reporting_cycle_id: Mapped[int] = mapped_column(
        ForeignKey("reporting_cycles.id"), index=True
    )

    # Kept alongside the denormalized fields below (not instead
    # of them) so a snapshot row can still be traced back to the
    # live Participant it came from - e.g. for Regenerate, or for
    # an admin asking "which of today's participants were on
    # August's roster."  Never used to re-derive name/email/
    # company at read time - see class docstring.
    participant_id: Mapped[int] = mapped_column(
        ForeignKey("participants.id"), index=True
    )

    name: Mapped[str] = mapped_column(String(255))
    email: Mapped[str] = mapped_column(String(255))
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"))
    company_name: Mapped[str] = mapped_column(String(255))
    program_phase: Mapped[str | None] = mapped_column(
        String(50), nullable=True
    )

    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )


class AttendanceRecord(Base):
    __tablename__ = "attendance_records"
    __table_args__ = (
        UniqueConstraint(
            "participant_id", "technology_id", "reporting_cycle_id",
            name="uq_attendance_participant_technology_cycle"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    # Leading column of the unique constraint below, which
    # Postgres/SQLite can also use as an index for queries
    # filtering on participant_id alone (leftmost-prefix
    # lookup) - a separate single-column index here would be
    # redundant.
    participant_id: Mapped[int] = mapped_column(
        ForeignKey("participants.id")
    )
    technology_id: Mapped[int] = mapped_column(
        ForeignKey("technologies.id"), index=True
    )
    reporting_cycle_id: Mapped[int] = mapped_column(
        ForeignKey("reporting_cycles.id"), index=True
    )

    # Deduplicated but uncapped minutes - see module docstring.
    raw_minutes: Mapped[int] = mapped_column(Integer, default=0)

    # False for records backfilled before the raw/capped split
    # existed, whose raw_minutes actually holds the CAPPED value
    # inherited from the source workbook (the true raw duration
    # was already overwritten by the cap by the time that
    # workbook was generated, and can't be recovered from it).
    # True for anything written by the live pipeline since,
    # where raw_minutes is a genuine uncapped total. Exists so
    # this limitation is explicit and queryable rather than
    # silently treating old and new records as equally reliable.
    raw_minutes_is_exact: Mapped[bool] = mapped_column(
        Boolean, default=True
    )

    # "Present" / "Absent" / "Ignored" / "Review" - mirrors the
    # text values written into the Excel cell today.
    status: Mapped[str] = mapped_column(String(20))

    # True if this value was filled in by automatic email
    # reconciliation (typo/domain-alias match) rather than a
    # direct email match - mirrors CORRECTED_FILL highlighting.
    is_corrected: Mapped[bool] = mapped_column(Boolean, default=False)

    # Which ingested file produced/last touched this record.
    # Nullable because backfilled historical rows won't have
    # one. This is what makes an overwrite auditable instead of
    # silent: if a new file's technology+cycle collides with an
    # existing record from a DIFFERENT source file, that's a
    # real anomaly (mislabeled topic, accidental duplicate) and
    # the ingestion layer should surface it rather than
    # overwrite quietly - a same-file re-run (e.g. rerunning
    # after fixing a typo in the source file) is expected and
    # fine to overwrite.
    source_batch_run_file_id: Mapped[int | None] = mapped_column(
        ForeignKey("batch_run_files.id"), nullable=True, index=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class UnmatchedAttendee(Base):
    """
    A queryable record of every Zoom/LMS attendee this run
    couldn't confidently attribute to a registered participant -
    previously this only ever surfaced as an orange "Review"
    cell in the Excel output (or a console printout), with
    nothing else to query. Backs the /reconciliation/pending API
    endpoint, i.e. the reconciliation review queue.
    """

    __tablename__ = "unmatched_attendees"
    __table_args__ = (
        UniqueConstraint(
            "reporting_cycle_id", "technology_id", "raw_email",
            name="uq_unmatched_cycle_technology_email"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    reporting_cycle_id: Mapped[int] = mapped_column(
        ForeignKey("reporting_cycles.id"), index=True
    )
    technology_id: Mapped[int] = mapped_column(
        ForeignKey("technologies.id"), index=True
    )

    raw_email: Mapped[str] = mapped_column(String(255))
    raw_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    attendance_minutes: Mapped[int] = mapped_column(Integer, default=0)

    # "Ignored" / "Needs Review" - see lr/rules/attendance_rules.py
    classification: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # NameReconciliation's best (highest-confidence) candidate
    # match for this attendee, if any - suggest-only, same as
    # the orange Excel highlight it replaces; never auto-applied
    # to attendance. Null when classification is "Ignored", or
    # when "Needs Review" but no candidate cleared the confidence
    # threshold (see lr/reconciliation/name_reconciliation.py).
    suggested_participant_id: Mapped[int | None] = mapped_column(
        ForeignKey("participants.id"), nullable=True, index=True
    )
    suggested_confidence: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )

    # "pending" / "approved" / "rejected" - a human decision,
    # separate from `classification` (which describes WHY the
    # pipeline couldn't place this attendee, not what a person
    # has since decided about it). Drives which bucket
    # /reconciliation/pending shows a row in. "rejected" means
    # someone looked at this and confirmed it should NOT be
    # linked to any registered participant - distinct from
    # "pending", which just means nobody's decided yet.
    review_status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending"
    )

    # Who last changed review_status via reject/reset (see
    # reconciliation_service.reject_unmatched /
    # reset_unmatched). Approvals record their "who" on the
    # ReconciliationMapping row instead (approved_by), joined in
    # at read time - this column exists for the two actions that
    # have nowhere else to record it.
    reviewed_by: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )

    # Set once a human approves a mapping for this raw_email
    # (see reconciliation_service.approve_mapping) - distinct
    # from suggested_participant_id, which is only ever a
    # candidate NameReconciliation proposed, never confirmed.
    # Null means never approved; once set (review_status also
    # becomes "approved"), this row is excluded from the default
    # /reconciliation/pending queue and its attendance has been
    # backfilled onto an AttendanceRecord for
    # resolved_participant_id.
    resolved_participant_id: Mapped[int | None] = mapped_column(
        ForeignKey("participants.id"), nullable=True, index=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    source_batch_run_file_id: Mapped[int | None] = mapped_column(
        ForeignKey("batch_run_files.id"), nullable=True, index=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class ReconciliationMapping(Base):
    """
    Replaces Reconciliation_Master.xlsx. A durable, global
    zoom_email -> registered participant mapping that, once
    approved, applies automatically to every future cycle.
    """

    __tablename__ = "reconciliation_mappings"

    id: Mapped[int] = mapped_column(primary_key=True)

    # Normalized (stripped/lowercased) before storage - the
    # earlier Excel-based version of this table skipped that
    # normalization on the values (only the column headers),
    # which this schema fixes at the source instead of relying
    # on every reader to remember to normalize.
    zoom_email: Mapped[str] = mapped_column(
        String(255), unique=True, index=True
    )

    registered_participant_id: Mapped[int] = mapped_column(
        ForeignKey("participants.id"), index=True
    )

    reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    confidence: Mapped[int | None] = mapped_column(Integer, nullable=True)

    approved_by: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    active: Mapped[bool] = mapped_column(Boolean, default=True)


class BatchRun(Base):
    __tablename__ = "batch_runs"

    id: Mapped[int] = mapped_column(primary_key=True)

    folder_path: Mapped[str] = mapped_column(String(500))

    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # "running" / "completed" / "completed_with_errors"
    status: Mapped[str] = mapped_column(String(30), default="running")

    files: Mapped[list["BatchRunFile"]] = relationship(
        back_populates="batch_run"
    )


class BatchRunFile(Base):
    __tablename__ = "batch_run_files"

    id: Mapped[int] = mapped_column(primary_key=True)

    batch_run_id: Mapped[int] = mapped_column(
        ForeignKey("batch_runs.id"), index=True
    )

    file_name: Mapped[str] = mapped_column(String(500))

    # "zoom" / "lms" / "unknown"
    detected_type: Mapped[str] = mapped_column(String(20))

    # "success" / "skipped" / "failed"
    status: Mapped[str] = mapped_column(String(20))
    detail: Mapped[str | None] = mapped_column(String(1000), nullable=True)

    reporting_cycle_id: Mapped[int | None] = mapped_column(
        ForeignKey("reporting_cycles.id"), nullable=True, index=True
    )
    technology_id: Mapped[int | None] = mapped_column(
        ForeignKey("technologies.id"), nullable=True, index=True
    )

    # The literal topic keyword this file was classified under
    # before alias resolution (e.g. "Role Model" or "PLS") -
    # both map to the same technology_id/report column, since
    # only one of the two is ever actually delivered in a given
    # month and whichever one it was fills that shared slot.
    # Kept here, not on Technology/AttendanceRecord, because
    # which label applies is a fact about this specific
    # ingested file, not about the technology or the person.
    detected_label: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )

    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )

    batch_run: Mapped["BatchRun"] = relationship(back_populates="files")


class User(Base):
    """
    Login account for the frontend/API. Deliberately basic for
    now (email + hashed password) - domain restriction
    (@nasscomfoundation.org) and everything else about who's
    allowed to sign up is enforced in lr/db/user_admin.py, not
    here, so it stays a business rule in code rather than a
    schema-level constraint. Real onboarding (OTP email
    verification) is planned but not built yet - see
    user_admin.py's docstring.
    """

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)

    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
