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

from datetime import date, datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    false,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from lr.core.option_sets import (
    DEEP_MENTORING_LINK_METHODS,
    DEEP_MENTORING_REVIEW_KINDS,
    DELIVERY_METHODS,
    DELIVERY_STATUSES,
    GROUP_TYPES,
    LIFECYCLE_STATUSES,
    MEETING_FORMATS,
    SESSION_TYPES,
)
from lr.core.roles import ROLES
from lr.db.base import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _in_check(column: str, values, name: str) -> CheckConstraint:
    """A CHECK that column holds one of values, built from the same
    constants the code uses so the model can't drift from them."""

    rendered = ", ".join(
        str(value) if isinstance(value, int) else f"'{value}'"
        for value in sorted(values)
    )
    return CheckConstraint(f"{column} IN ({rendered})", name=name)


def _external_ref_constraints(table: str) -> tuple:
    """external_system/external_ref: unique as a pair, and set
    together or not at all (see migration e5b1c7d90a24)."""

    return (
        UniqueConstraint(
            "external_system", "external_ref", name=f"uq_{table}_external_ref"
        ),
        CheckConstraint(
            "(external_system IS NULL) = (external_ref IS NULL)",
            name=f"ck_{table}_external_ref_pair",
        ),
    )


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
    #
    # Superseded 2026-10: until then, "Role Model" was recorded
    # as an alias of this row (see TechnologyAlias below) rather
    # than its own Technology, on the theory that PLS and Role
    # Model were two distinct sessions sharing one report column
    # because only one of them was ever delivered in a given
    # month. September 2026 had both in the same cycle, and the
    # shared row meant whichever file was processed second
    # silently overwrote every AttendanceRecord the first one had
    # just written (see ARCHITECTURE_CONTRACT.md). "Role Model"
    # now has its own independent Technology row and its own
    # report column - this row's name no longer stands in for it.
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
    An alternate name a technology is also known by - used when
    generating output, to resolve either name to the same column
    regardless of which one a given session was actually called.
    Purely an output-generation concern - nothing else in the
    schema needs to know about aliases.

    Superseded 2026-10: "Role Model" no longer aliases "PLS" (see
    the note on Technology.name) - there are currently no
    configured aliases (lr/db/roster_sync.py's
    CANONICAL_ALIAS_PAIRS is empty), and sync_technologies()
    retracts any alias row no longer configured there. Kept as a
    mechanism, not deleted, for a genuine future rename.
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

    # Indexed for the ORDER BY, not the search: every participant
    # listing sorts by company then name. The name search is a
    # LIKE '%...%', which no plain index can help.
    name: Mapped[str] = mapped_column(String(255), index=True)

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

    # Row position within their company's worksheet, lower first.
    # Exists because the roster-snapshot pipeline (see
    # lr/db/roster_snapshot.py) has no other stable ordering to fall
    # back on: a plain SELECT with no ORDER BY can return rows in a
    # different order on every run, which is exactly what made
    # September 2026's report reorder itself relative to August with
    # no code change and no warning. Backfilled once from August 2026's
    # workbook (the last report generated the old, pre-snapshot way,
    # so its row order is the one everyone's used to reading) - see
    # lr/db/backfill_roster_order.py. NULL for anyone who wasn't on
    # that roster (new hires); they sort after everyone who has a
    # value, in a stable id order, rather than being interleaved.
    roster_order: Mapped[int | None] = mapped_column(
        Integer, nullable=True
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

    # The roster-snapshot lifecycle state for this cycle:
    #   "none"        - never captured. Covers BOTH a grandfathered
    #                   pre-feature cycle (June/July/August 2026 -
    #                   see ROSTER_SNAPSHOTS.md ground rule 5) and a
    #                   genuinely new cycle in the brief instant
    #                   before its first capture. Generation falls
    #                   back to pre-snapshot behavior for this state
    #                   (existing baked-in rows / full live roster) -
    #                   see lr/db/roster_snapshot.py.
    #   "frozen"      - has a valid, current, authoritative snapshot.
    #                   latest_snapshot_version points at it.
    #   "invalidated" - an admin explicitly reset a previously-frozen
    #                   snapshot (see lr/db/roster_snapshot.py:
    #                   reset_snapshot) because it was captured
    #                   wrong. Generation refuses to proceed in this
    #                   state - no silent live-roster fallback, no
    #                   silent reuse of the invalidated rows. A
    #                   replacement must be explicitly captured
    #                   (capture_replacement_snapshot) before this
    #                   cycle can be generated or regenerated again.
    snapshot_status: Mapped[str] = mapped_column(
        String(20), default="none", server_default="none"
    )

    # Which ReportingCycleParticipant.snapshot_version is the one
    # referred to by snapshot_status above - "frozen" means this
    # version is authoritative; "invalidated" means this is the
    # version that got invalidated (kept, not cleared, so the UI can
    # still show "previous snapshot: v1, 416 participants"). None
    # while snapshot_status is "none".
    latest_snapshot_version: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )


class ReportingCycleParticipant(Base):
    """
    A cycle's frozen roster snapshot - one row per participant
    who was active and non-SPOC at the moment this VERSION was
    captured (see lr/db/roster_snapshot.py:capture_snapshot /
    capture_replacement_snapshot). See ROSTER_SNAPSHOTS.md for the
    full design rationale.

    Fields are deliberately denormalized (name/email/company_id/
    company_name/program_phase) rather than a live join to
    Participant - captured as they were AT SNAPSHOT TIME. A
    later edit to that participant's record (name, email,
    company, even deactivation) must never silently rewrite a
    past cycle's history; only a fresh capture for a NEW cycle (or
    a new version of THIS cycle, via the explicit reset/replace
    workflow) ever sees the updated Participant row. There is
    deliberately no updated_at column - a row, once written, is
    never modified, only ever superseded by a later version.

    snapshot_version distinguishes which "generation" of the
    snapshot a row belongs to: normally always 1 (a cycle's
    snapshot is captured once, ever), but 2+ after an admin resets
    an incorrectly-captured snapshot and a replacement is
    explicitly captured (see ReportingCycle.snapshot_status /
    reset_snapshot / capture_replacement_snapshot). Old versions'
    rows are NEVER deleted when a new one is captured - they stay
    as the historical record of what the invalidated snapshot
    actually contained, which is exactly what
    ReportingCycleSnapshotEvent.participant_count would otherwise
    have no way to verify independently.
    """

    __tablename__ = "reporting_cycle_participants"
    __table_args__ = (
        UniqueConstraint(
            "reporting_cycle_id", "participant_id", "snapshot_version",
            name="uq_reporting_cycle_participant_version"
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
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    company_name: Mapped[str] = mapped_column(String(255))
    program_phase: Mapped[str | None] = mapped_column(
        String(50), nullable=True
    )

    # See class docstring. Defaults to 1 - the vast majority of
    # cycles will only ever have one version, ever.
    snapshot_version: Mapped[int] = mapped_column(
        Integer, default=1, server_default="1"
    )

    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )


class ReportingCycleSnapshotEvent(Base):
    """
    Append-only audit trail for the roster-snapshot lifecycle -
    same role ParticipantAuditLog plays for participant edits, but
    scoped to cycle-level snapshot capture/reset events instead.
    Exists because ReportingCycleParticipant rows themselves have
    nowhere to record WHO captured them and WHY a previous version
    was invalidated - that context lives here instead.

    Every capture (the routine, automatic first-capture during
    normal pipeline processing, AND an explicit admin replacement
    capture) gets a "captured" row; every reset gets a "reset" row.
    This is deliberately one small table for both event kinds
    rather than two, since they're the same shape (cycle, version,
    actor, optional reason, participant count, when) and are always
    read together to reconstruct one cycle's full history.
    """

    __tablename__ = "reporting_cycle_snapshot_events"

    id: Mapped[int] = mapped_column(primary_key=True)

    reporting_cycle_id: Mapped[int] = mapped_column(
        ForeignKey("reporting_cycles.id"), index=True
    )

    # "captured" / "reset"
    event_type: Mapped[str] = mapped_column(String(20))

    # For "captured": the version just created. For "reset": the
    # version that was just invalidated.
    snapshot_version: Mapped[int] = mapped_column(Integer)

    # The email of the admin who took an explicit action, or the
    # fixed label "system:pipeline" for an automatic first capture
    # that happened as a side effect of normal file processing (no
    # human decided to do it, so there's no admin to attribute it
    # to) - never null, so every row is attributable to SOMETHING.
    actor: Mapped[str] = mapped_column(String(255))

    # Required for "reset" (why the snapshot was wrong); always
    # null for "captured" - an automatic or replacement capture
    # doesn't have a "reason" the way an admin's deliberate
    # invalidation does.
    reason: Mapped[str | None] = mapped_column(String(1000), nullable=True)

    # How many participants were in the snapshot this event
    # concerns - captured redundantly here (not just derived by
    # counting ReportingCycleParticipant rows at read time) so this
    # event row is a self-contained historical record even if
    # something else about the participant rows is ever
    # investigated or changed.
    participant_count: Mapped[int] = mapped_column(Integer)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )


class AttendanceRecord(Base):
    __tablename__ = "attendance_records"
    __table_args__ = (
        # NULLS NOT DISTINCT: a null session_date (LMS, and every
        # record written before sessions existed) is still one
        # record per participant/technology/cycle, not unlimited.
        UniqueConstraint(
            "participant_id", "technology_id", "reporting_cycle_id", "session_date",
            name="uq_attendance_participant_technology_cycle_session",
            postgresql_nulls_not_distinct=True,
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

    # The day this session ran (the Zoom export's Actual Start
    # Time). A technology can run more than once in a month -
    # November 2026 had Cyber Security on the 12th and the 27th -
    # and each session is its own record and its own report
    # column ("Cyber Security 1", "Cyber Security 2", in date
    # order; see lr/reports/session_columns.py). Null for LMS,
    # which has no sessions, and for records written before this
    # existed - the first dated file for that technology and cycle
    # takes those over (write_path.write_attendance()).
    session_date: Mapped[date | None] = mapped_column(Date, nullable=True)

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
    status: Mapped[str] = mapped_column(String(20), index=True)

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


class AttendanceCorrection(Base):
    """
    Append-only log of a person changing an AttendanceRecord by hand
    (lr/db/attendance_corrections.py) - e.g. a Review cell resolved,
    or minutes moved from the wrong participant to the right one.
    The record itself holds the corrected value; this keeps the value
    it replaced, who changed it, and why. A record with any row here
    is not overwritten when its file is processed again (see
    write_path.write_attendance()).
    """

    __tablename__ = "attendance_corrections"

    id: Mapped[int] = mapped_column(primary_key=True)

    attendance_record_id: Mapped[int] = mapped_column(
        ForeignKey("attendance_records.id"), index=True
    )
    participant_id: Mapped[int] = mapped_column(ForeignKey("participants.id"))
    technology_id: Mapped[int] = mapped_column(ForeignKey("technologies.id"))
    reporting_cycle_id: Mapped[int] = mapped_column(
        ForeignKey("reporting_cycles.id"), index=True
    )

    # Null when the record didn't exist before this correction.
    old_raw_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    old_status: Mapped[str | None] = mapped_column(String(20), nullable=True)

    new_raw_minutes: Mapped[int] = mapped_column(Integer)
    new_status: Mapped[str] = mapped_column(String(20))

    reason: Mapped[str] = mapped_column(String(1000))
    corrected_by: Mapped[str] = mapped_column(String(255))
    # The corrections file this came from, if any.
    source: Mapped[str | None] = mapped_column(String(500), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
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
        # raw_identity_id is null on every row that has an email, so
        # with NULLS NOT DISTINCT this is still one row per email per
        # session; a Teams guest with no email is one row per
        # identity per session.
        UniqueConstraint(
            "reporting_cycle_id", "technology_id", "session_date",
            "raw_email", "raw_identity_id",
            name="uq_unmatched_cycle_technology_session_attendee",
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint(
            "raw_email IS NOT NULL OR raw_identity_id IS NOT NULL",
            name="ck_unmatched_attendees_email_or_identity",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    reporting_cycle_id: Mapped[int] = mapped_column(
        ForeignKey("reporting_cycles.id"), index=True
    )
    technology_id: Mapped[int] = mapped_column(
        ForeignKey("technologies.id"), index=True
    )

    # Which session of that technology this attendee was in - same
    # meaning as AttendanceRecord.session_date.
    session_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    # Null only for a Teams guest who joined with no email address
    # (an anonymous or external join) - raw_identity_id holds their
    # Teams identity instead. Approving one credits that session
    # only (reconciliation_service.approve_guest); with no address
    # there is nothing a permanent ReconciliationMapping could key on.
    raw_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    raw_identity_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    raw_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    attendance_minutes: Mapped[int] = mapped_column(Integer, default=0)

    # "Ignored" / "Needs Review" - see lr/rules/attendance_rules.py
    # Both this and review_status below are the reconciliation
    # queue's standing filters, and the dashboard counts the
    # combination of them on every visit.
    classification: Mapped[str] = mapped_column(String(20), index=True)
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
        String(20), default="pending", server_default="pending", index=True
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
    attendee email -> registered participant mapping that, once
    approved, applies automatically to every future cycle.
    """

    __tablename__ = "reconciliation_mappings"

    id: Mapped[int] = mapped_column(primary_key=True)

    # The address an attendee joined a session with. Was zoom_email
    # (renamed in migration e5b1c7d90a24, contract E3): Teams
    # attendance resolves through this same mapping, so the name
    # must not assume a provider. The pipeline's DataFrames still
    # call the column "zoom_email" - that's the Reconciliation
    # Master file's format, not this table's.
    #
    # Normalized (stripped/lowercased) before storage - the
    # earlier Excel-based version of this table skipped that
    # normalization on the values (only the column headers),
    # which this schema fixes at the source instead of relying
    # on every reader to remember to normalize.
    source_email: Mapped[str] = mapped_column(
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

    # Indexed for the dashboard's "most recent runs" ORDER BY DESC.
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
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
    # Mirrors migration d7f3a2c91e40. Built from lr/core/roles.py so the
    # model can't drift from the code; tests/test_roles.py checks the
    # live database constraint agrees.
    __table_args__ = (
        CheckConstraint(
            "role IN (" + ", ".join(f"'{role}'" for role in sorted(ROLES)) + ")",
            name="ck_users_role",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))

    # One of lr/core/roles.py's ROLES. The human tiers form a ladder
    # (a super_admin holds admin's grant too); "service" is a machine
    # role on its own branch that reaches only routes naming it.
    role: Mapped[str] = mapped_column(
        String(20), default="admin", server_default="admin"
    )

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )


class Group(Base):
    """
    A targeting set - who a session invitation goes to. NOT an
    employer: that is Company, one per participant, and reporting
    keys off it. Dataverse used one table (new_companies, displayed
    as "Group") for both jobs; this schema deliberately doesn't.

    A group of type Company usually mirrors one company, but that
    is a convenience, not a constraint - nothing may rely on it,
    and there is no foreign key to companies on purpose.
    """

    __tablename__ = "groups"
    __table_args__ = (
        _in_check("type", GROUP_TYPES, "ck_groups_type"),
        *_external_ref_constraints("groups"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))

    # Dataverse Group Type integer, verbatim - see
    # lr/core/option_sets.py. Integer, not SmallInteger: option
    # values start at 100000000, past SMALLINT's 32767.
    type: Mapped[int] = mapped_column(Integer)

    # Set only for a group mirrored from another system. During the
    # transition the send engine hands over a Dataverse Group GUID,
    # resolved through these (contract D16).
    external_system: Mapped[str | None] = mapped_column(String(50), nullable=True)
    external_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)

    active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=true()
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )


class GroupMember(Base):
    """
    Many-to-many on purpose: a participant can be in a partner
    Company group and a Deep Mentoring cohort at the same time.
    The composite primary key is the UNIQUE (group_id,
    participant_id).
    """

    __tablename__ = "group_members"

    group_id: Mapped[int] = mapped_column(
        ForeignKey("groups.id"), primary_key=True
    )
    participant_id: Mapped[int] = mapped_column(
        ForeignKey("participants.id"), primary_key=True, index=True
    )

    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    added_by: Mapped[str] = mapped_column(String(255))


class DistributionList(Base):
    """What a Campaign targets: one list, N groups (E16)."""

    __tablename__ = "distribution_lists"
    __table_args__ = _external_ref_constraints("distribution_lists")

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))

    external_system: Mapped[str | None] = mapped_column(String(50), nullable=True)
    external_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)

    active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=true()
    )


class DistributionListGroup(Base):
    """Many-to-many lists <-> groups (E17). Dataverse could only
    make this one-to-many because a Group there was a company row."""

    __tablename__ = "distribution_list_groups"

    distribution_list_id: Mapped[int] = mapped_column(
        ForeignKey("distribution_lists.id"), primary_key=True
    )
    group_id: Mapped[int] = mapped_column(
        ForeignKey("groups.id"), primary_key=True, index=True
    )


class ScheduledSession(Base):
    """
    One session and its invitation - the successor to the Dataverse
    Campaign, which is new_sessions under a display rename. A
    Campaign is always an invitation to exactly one time-bound
    session (Stream B, Q10).

    During the transition these rows are created by
    POST /send-engine/sessions, upserted by external_ref (contract
    D17), so cutover inherits real history in this shape. A row can
    also come from POST /send-engine/deliveries's fallback when a
    session POST was missed (contract D23) - that path supplies only
    external_ref, so every other column has to tolerate being null
    until a real /sessions call fills them in.

    session_type is nullable and never written by either endpoint
    (contract D22): Stream B confirmed Dataverse's trigger omits
    new_sessiontype entirely (OData drops null fields) rather than
    sending a real value, and nothing downstream reads this column
    yet - the Group Type <-> SessionType rule it exists for is
    deferred. The column and its option-set CHECK stay, as the
    documented target shape for whenever that rule is built; nothing
    here should add a fetch for it in the meantime.

    Deliberately absent until something writes them: an invitation
    send status (the transition rows have none that would be true -
    "draft" on an already-sent Campaign is false data), and the
    target distribution list.

    The graph_* columns are POST /sessions/{id}/meeting's output
    (lr/api/routers/graph_meetings.py) - a Teams meeting created via
    Microsoft Graph for this session. graph_event_id is the
    idempotency marker (see graph_meeting_service.py): it is always
    present the moment Graph returns success, unlike
    graph_online_meeting_id, which is resolved by a second,
    best-effort Graph lookup that can briefly lag behind the first
    call and so must tolerate staying null on an otherwise-successful
    creation.

    group_id/sequence_number are Deep Mentoring Phase 2's (see
    lr/deep_mentoring/db_import.py and DEEP_MENTORING.md) - a Deep
    Mentoring session lives in this same table rather than a parallel
    one, reusing scheduling/Graph-meeting-creation machinery that
    already exists here. Both nullable and untouched by every
    send-engine code path; a Deep Mentoring row always has
    external_system/external_ref NULL, so it can never collide with
    the send engine's upsert-by-external-ref (contract D17).
    """

    __tablename__ = "scheduled_sessions"
    __table_args__ = (
        _in_check("session_type", SESSION_TYPES, "ck_scheduled_sessions_session_type"),
        _in_check(
            "delivery_method", DELIVERY_METHODS, "ck_scheduled_sessions_delivery_method"
        ),
        _in_check(
            "lifecycle_status", LIFECYCLE_STATUSES,
            "ck_scheduled_sessions_lifecycle_status",
        ),
        _in_check(
            "meeting_format", MEETING_FORMATS, "ck_scheduled_sessions_meeting_format"
        ),
        *_external_ref_constraints("scheduled_sessions"),
        UniqueConstraint(
            "graph_event_id", name="uq_scheduled_sessions_graph_event_id"
        ),
        UniqueConstraint(
            "graph_online_meeting_id",
            name="uq_scheduled_sessions_graph_online_meeting_id",
        ),
        # A group can't hold two Deep Mentoring sessions with the
        # same sequence number. Partial: non-Deep-Mentoring rows
        # (group_id NULL) are exempt rather than merely tolerated by
        # SQL's usual NULL-is-distinct behavior, so the constraint's
        # intent stays explicit if group_id is ever made non-nullable
        # for some other row shape later.
        Index(
            "uq_scheduled_sessions_group_sequence",
            "group_id", "sequence_number",
            unique=True,
            postgresql_where=text("group_id IS NOT NULL"),
            sqlite_where=text("group_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    # Nullable until Stream B confirms the Campaign definition marks
    # them required: rejecting a real delivery-log write over a
    # missing title would lose history, which is worse.
    subject: Mapped[str | None] = mapped_column(String(500), nullable=True)
    webinar_title: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # Nullable per D22 - see class docstring. A CHECK still applies
    # once a value IS written: Postgres CHECK passes automatically on
    # NULL, so relaxing NOT NULL needed no change to the constraint.
    session_type: Mapped[int | None] = mapped_column(Integer, nullable=True)
    delivery_method: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Stored in UTC. IST is applied when an invitation is rendered,
    # never in the stored value. Nullable because the D23 fallback
    # row (created from a delivery with no prior /sessions call)
    # doesn't have these yet - a real /sessions POST fills them in.
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    timezone: Mapped[str] = mapped_column(
        String(64), default="Asia/Kolkata", server_default="Asia/Kolkata"
    )

    lifecycle_status: Mapped[str] = mapped_column(
        String(20), default="scheduled", server_default="scheduled"
    )

    external_system: Mapped[str | None] = mapped_column(String(50), nullable=True)
    external_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Set together by POST /sessions/{id}/meeting - see class
    # docstring. All nullable: no row has these until that endpoint
    # is called on it, and graph_online_meeting_id can stay null even
    # after a successful call (see graph_meeting_service.py).
    graph_event_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    graph_online_meeting_id: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    graph_join_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    graph_ical_uid: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Deep Mentoring Phase 2 - see class docstring. group_id is the
    # Mentoring Group (groups.type == 100000001) this session belongs
    # to; sequence_number is the admin-chosen session number (D3 in
    # DEEP_MENTORING.md), e.g. 1, 2, 3.
    group_id: Mapped[int | None] = mapped_column(
        ForeignKey("groups.id"), nullable=True
    )
    sequence_number: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Which monthly report this session's Teams attendance goes into
    # (lr/api/services/teams_attendance_service.py). Set on the
    # Sessions page, pre-filled from the subject when it follows the
    # Zoom Topic format. Month and year are not stored: they come
    # from starts_at in India time, as a Zoom file's come from its
    # Actual Start Time. Null on Deep Mentoring sessions, which have
    # their own attendance tables.
    technology_id: Mapped[int | None] = mapped_column(
        ForeignKey("technologies.id"), nullable=True, index=True
    )
    cohort: Mapped[str | None] = mapped_column(String(50), nullable=True)
    phase: Mapped[str | None] = mapped_column(String(50), nullable=True)

    # "lecture" / "doubt_clearing" (MEETING_FORMATS) - picks the
    # Teams meeting settings (attendee mic on only for
    # doubt-clearing). Null until someone chooses; the Sessions page
    # preselects lecture.
    meeting_format: Mapped[str | None] = mapped_column(String(20), nullable=True)

    trainers: Mapped[list["Trainer"]] = relationship(
        secondary="scheduled_session_trainers", order_by="Trainer.name"
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class Trainer(Base):
    """
    Someone who delivers sessions. The same trainers return month
    after month, so they are entered once and picked per session
    (ScheduledSessionTrainer). A session's trainers are left out of
    its Teams attendance (counted in the summary, never queued for
    review), and will be its only presenters once meeting settings
    are applied after creation.
    """

    __tablename__ = "trainers"
    __table_args__ = (UniqueConstraint("email", name="uq_trainers_email"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))

    # Stored stripped and lowercased, like every other address here.
    email: Mapped[str] = mapped_column(String(255))

    # Staff of the Foundation (same Microsoft 365 tenant) rather than
    # an external expert.
    is_internal: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )

    # Entra object ID, when known. Whether an external trainer can be
    # made presenter by email alone is still to be confirmed (2d).
    entra_object_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # Retired rather than deleted: past sessions still name them.
    active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=true()
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class ScheduledSessionTrainer(Base):
    __tablename__ = "scheduled_session_trainers"

    session_id: Mapped[int] = mapped_column(
        ForeignKey("scheduled_sessions.id"), primary_key=True
    )
    trainer_id: Mapped[int] = mapped_column(
        ForeignKey("trainers.id"), primary_key=True, index=True
    )


class SessionRecipient(Base):
    """
    Per-recipient delivery log (E2), the successor to
    new_CampaignRecipients. One row per (session, participant):
    a repeated report for the same pair updates the row and counts
    the attempt instead of adding a duplicate.
    """

    __tablename__ = "session_recipients"
    __table_args__ = (
        UniqueConstraint("session_id", "participant_id", name="uq_session_recipient"),
        _in_check(
            "delivery_status", DELIVERY_STATUSES,
            "ck_session_recipients_delivery_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    # Leading column of the unique pair, so no separate index.
    session_id: Mapped[int] = mapped_column(ForeignKey("scheduled_sessions.id"))
    participant_id: Mapped[int] = mapped_column(
        ForeignKey("participants.id"), index=True
    )

    recipient_name: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # The address as it was when the delivery was logged. Email
    # corrections are forward-only; the log must not change with them.
    recipient_email: Mapped[str] = mapped_column(String(255))

    # "sent" / "failed" today; the Graph path adds more.
    delivery_status: Mapped[str] = mapped_column(String(20))
    error_detail: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    attempt_count: Mapped[int] = mapped_column(
        Integer, default=1, server_default="1"
    )
    last_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )


class GraphAttendanceRaw(Base):
    """
    One fetch of one Microsoft Graph attendance report (item D) - a
    dedicated table, not a column on ScheduledSession, because a
    meeting's attendance report can legitimately be fetched more than
    once (Graph reports can take time to finalize after a session
    ends), so this is a 1:many history rather than a single value a
    re-fetch would silently clobber. TeamsParser and the reconciliation
    ladder re-run against raw_response without re-hitting Graph -
    see lr/api/services/graph_attendance_service.py.
    """

    __tablename__ = "graph_attendance_raw"

    id: Mapped[int] = mapped_column(primary_key=True)
    scheduled_session_id: Mapped[int] = mapped_column(
        ForeignKey("scheduled_sessions.id"), index=True
    )

    # Denormalized off the session row at fetch time: which Graph
    # meeting/report this came from, so a row is self-describing even
    # if the session's own graph_online_meeting_id ever changes.
    graph_online_meeting_id: Mapped[str] = mapped_column(String(255))
    graph_report_id: Mapped[str] = mapped_column(String(255))

    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    raw_response: Mapped[dict] = mapped_column(JSON)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )


class CompanyEmailDomain(Base):
    """
    An email domain that identifies a company, for intake's company
    resolution (E12). A child table rather than an array on
    companies because the UNIQUE on domain is the whole point: a
    domain resolving to two companies makes the signal meaningless.
    """

    __tablename__ = "company_email_domains"
    __table_args__ = (
        UniqueConstraint("domain", name="uq_company_email_domains_domain"),
        CheckConstraint(
            "domain = lower(domain)", name="ck_company_email_domains_lowercase"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    domain: Mapped[str] = mapped_column(String(255))


class DeepMentoringAttendance(Base):
    """
    One row per (scheduled_session, participant) actually seen in a
    Deep Mentoring Zoom/Teams export - deliberately NOT keyed through
    group_members. group_members' shape (composite PK, no surrogate
    id) stays exactly as the send engine already relies on it; Deep
    Mentoring membership uses it unchanged (db_import.py), and
    attendance never versions it.

    Instead, each row snapshots how the person was identified AT
    CAPTURE TIME: roster_email/roster_name/link_method/link_score are
    copied from that run's roster_linker.py result, not looked up
    live. A later roster-link correction (a different email in
    roster_overrides.csv, say) changes only rows captured after it -
    history recorded here never gets silently reattributed to a
    different participant it wasn't actually attributed to at the
    time. minutes is stored for dedup/debugging; presence itself is
    derived from row existence (D2 - appearing at all is present,
    regardless of duration), never a stored boolean.
    """

    __tablename__ = "deep_mentoring_attendance"
    __table_args__ = (
        UniqueConstraint(
            "scheduled_session_id", "participant_id",
            name="uq_deep_mentoring_attendance_session_participant",
        ),
        _in_check(
            "link_method", DEEP_MENTORING_LINK_METHODS,
            "ck_deep_mentoring_attendance_link_method",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    scheduled_session_id: Mapped[int] = mapped_column(
        ForeignKey("scheduled_sessions.id")
    )
    participant_id: Mapped[int] = mapped_column(
        ForeignKey("participants.id"), index=True
    )

    # The roster identity this row was matched under, and how -
    # copied at capture time, not a live join (see class docstring).
    roster_email: Mapped[str] = mapped_column(String(255))
    roster_name: Mapped[str] = mapped_column(String(255))
    link_method: Mapped[str] = mapped_column(String(30))
    link_score: Mapped[float | None] = mapped_column(Float, nullable=True)

    # The Zoom/Teams export file this row came from.
    source: Mapped[str] = mapped_column(String(255))
    minutes: Mapped[int] = mapped_column(Integer)

    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )


class DeepMentoringReviewQueue(Base):
    """
    Deep Mentoring's review queue - two kinds share one table, told
    apart by kind: "roster_link" (raised by db_import.py at import
    time, before any session exists for the group - scheduled_session_id
    is NULL, linking isn't session-specific) and "zoom_attendee"
    (raised when a session's export is processed, an attendee nobody
    could confidently match). Deliberately separate from
    unmatched_attendees: that table's shape (required
    reporting_cycle_id/technology_id/raw_email, and a unique
    constraint built around the monthly reporting cycle) doesn't fit
    either Deep Mentoring question without loosening it for a second,
    structurally different use case that has nothing to do with the
    monthly Zoom/WWRT pipeline.
    """

    __tablename__ = "deep_mentoring_review_queue"
    __table_args__ = (
        _in_check(
            "kind", DEEP_MENTORING_REVIEW_KINDS,
            "ck_deep_mentoring_review_queue_kind",
        ),
        CheckConstraint(
            "(resolved_at IS NULL) = (resolved_by IS NULL)",
            name="ck_deep_mentoring_review_queue_resolution_pair",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id"), index=True)
    scheduled_session_id: Mapped[int | None] = mapped_column(
        ForeignKey("scheduled_sessions.id"), nullable=True
    )

    kind: Mapped[str] = mapped_column(String(20))
    raw_name: Mapped[str] = mapped_column(String(255))
    raw_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # A zoom_attendee row's observed minutes (matcher.py's
    # MatchOutcome.review_rows) - always NULL for a roster_link row,
    # which isn't session-specific and has no minutes of its own.
    minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # roster_linker.py's/matcher.py's top-3-candidates list, verbatim
    # - {candidate_name, candidate_email, name_score, username_score,
    # score} per entry, no confidence floor (see roster_linker.py).
    candidates: Mapped[list | None] = mapped_column(JSON, nullable=True)

    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    resolved_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    resolution: Mapped[str | None] = mapped_column(String(500), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )


class DeepMentoringRosterLink(Base):
    """
    Per (group_id, participant_id) - group_members' own composite
    key, with a composite FK back to it so a roster link can never
    exist for a non-membership - the ROSTER-SIDE identity that got
    this pair linked: roster_email/roster_name as typed on the
    roster form (sometimes a different address/spelling of the same
    person than the Postgres participant record - see
    roster_linker.py's module docstring for why), link_method/
    link_score (how db_import.py resolved it), and who/when imported
    it.

    Exists so the attendance-upload endpoint never reads the roster
    workbook or roster_overrides.csv, and never recomputes
    roster-linking, at request time - a deployed server has neither
    file. Only lr/deep_mentoring/db_import.py's deliberate,
    out-of-band roster import writes or updates this table; see
    attendance_import.py's docstring for the request-time read path
    this replaces.
    """

    __tablename__ = "deep_mentoring_roster_links"
    __table_args__ = (
        ForeignKeyConstraint(
            ["group_id", "participant_id"],
            ["group_members.group_id", "group_members.participant_id"],
            name="fk_deep_mentoring_roster_links_group_member",
        ),
        _in_check(
            "link_method", DEEP_MENTORING_LINK_METHODS,
            "ck_deep_mentoring_roster_links_link_method",
        ),
    )

    group_id: Mapped[int] = mapped_column(primary_key=True)
    participant_id: Mapped[int] = mapped_column(primary_key=True, index=True)

    roster_email: Mapped[str] = mapped_column(String(255))
    roster_name: Mapped[str] = mapped_column(String(255))
    link_method: Mapped[str] = mapped_column(String(30))
    link_score: Mapped[float | None] = mapped_column(Float, nullable=True)

    imported_by: Mapped[str] = mapped_column(String(255))
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )


class DeepMentoringWarning(Base):
    """
    One informational warning from matching one Zoom export against
    one (group, session) - matcher.py's MatchOutcome.warnings
    (filename_mismatch, group_inference_disagreement), persisted so
    the database-backed workbook export has a Warnings sheet to draw
    on. Never "resolved" like a review row - nothing needs to act on
    one, it's context for whoever's reading the workbook.

    Replaced wholesale by attendance_import.py on every upload for
    that session (delete then re-insert) - a warning is a function
    of the CURRENT Zoom file and CURRENT roster state, not something
    to accumulate history for, same as Phase 1's workbook always
    regenerating from scratch.
    """

    __tablename__ = "deep_mentoring_warnings"

    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id"), index=True)
    scheduled_session_id: Mapped[int | None] = mapped_column(
        ForeignKey("scheduled_sessions.id"), nullable=True, index=True
    )

    type: Mapped[str] = mapped_column(String(50))
    detail: Mapped[str] = mapped_column(String(1000))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
