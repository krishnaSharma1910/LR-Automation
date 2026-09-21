"""
=========================================================
Learning Report Automation

Module:
    roster_snapshot.py

Purpose:
    Captures, reads, and - when an admin needs to correct a
    mistake - resets and replaces a reporting cycle's frozen
    roster snapshot. See ROSTER_SNAPSHOTS.md for the full design
    rationale and the reset/replace lifecycle design.

    Wired into the live pipeline as of Phase 5 cutover (main.py).

    Lifecycle (ReportingCycle.snapshot_status):
      "none"        - never captured. Covers a grandfathered
                      pre-feature cycle (June/July/August 2026 -
                      ground rule 5) and a genuinely new cycle in
                      the brief instant before its first capture.
      "frozen"      - has a valid, current, authoritative snapshot
                      at ReportingCycle.latest_snapshot_version.
      "invalidated" - an admin explicitly reset a wrong snapshot.
                      Generation refuses to proceed (no silent
                      reuse, no silent live-roster fallback) until
                      an explicit replacement is captured.

    Normal generation code (capture_snapshot, and by extension
    generate_from_snapshot/regenerate_cycle) NEVER transitions a
    cycle out of "invalidated" - only capture_replacement_snapshot
    does, and only because an admin explicitly called it.

    Every capture is scoped to the cycle's own phase (see
    _company_roster_rows/_participant_matches_cycle_phase): a
    participant who only enrolled in Phase 1 never ends up on a
    Phase 2 cycle's roster, and vice versa - someone who enrolled
    in "Phase 1+2" belongs on both.

Version:
    v2.0.0

Author:
    Krishna Sharma
=========================================================
"""

import re

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from lr.core.logger import Logger
from lr.db.models import (
    Company,
    Participant,
    ReportingCycle,
    ReportingCycleParticipant,
    ReportingCycleSnapshotEvent,
)

# Attributed actor for a capture that happens automatically, as a
# side effect of normal file processing, with no admin behind it -
# distinct from a real email, but still a non-null, meaningful
# value so every ReportingCycleSnapshotEvent row is attributable
# to something.
SYSTEM_ACTOR = "system:pipeline"


class SnapshotLifecycleError(Exception):
    """Base class for every snapshot-lifecycle rule violation
    below - callers that don't need to distinguish the specific
    reason can catch just this."""


class SnapshotInvalidatedError(SnapshotLifecycleError):
    """Raised when something tries to use or auto-capture a
    snapshot for a cycle an admin has explicitly invalidated. The
    fix is capture_replacement_snapshot(), never automatic."""


class NoSnapshotToResetError(SnapshotLifecycleError):
    """Raised by reset_snapshot() for a cycle with no frozen
    snapshot to reset - either grandfathered (never had one, by
    design) or already invalidated. Reset is a transition FROM
    "frozen" only."""


class SnapshotAlreadyInvalidatedError(SnapshotLifecycleError):
    """Raised by reset_snapshot() when the cycle is already
    invalidated - a second reset attempt (a genuine double-click,
    or two admins racing) is rejected rather than silently
    creating a duplicate reset event."""


class SnapshotNotInvalidatedError(SnapshotLifecycleError):
    """Raised by capture_replacement_snapshot() for a cycle that
    isn't currently invalidated - replacement capture is a
    transition FROM "invalidated" only, never a way to recapture a
    perfectly fine "frozen" snapshot or to give a "none" cycle its
    first one (that happens automatically, see capture_snapshot)."""


def _participant_matches_cycle_phase(
    program_phase: str | None, cycle_phase: str
) -> bool:
    """
    True if a participant belongs on the roster for a cycle whose
    ReportingCycle.phase is cycle_phase (e.g. "1", "2"). A
    participant's own program_phase can name more than one phase
    at once ("Phase 1+2" - they enrolled in both), so this checks
    whether cycle_phase's digit appears anywhere in program_phase
    rather than requiring an exact string match: "Phase 1" and
    "Phase 1+2" both belong on a phase-"1" cycle's roster; "Phase
    2" and "Phase 1+2" both belong on a phase-"2" cycle's roster;
    "Phase 1" alone does NOT belong on a phase-"2" cycle's roster,
    and vice versa.

    A participant with no phase recorded at all matches every
    cycle - a missing phase is a data gap to surface and fix (see
    the caller's logging), not a reason to silently drop someone
    from a report they may well belong in.
    """

    if not program_phase:
        return True

    return cycle_phase in re.findall(r"\d+", program_phase)


def _company_roster_rows(
    session: Session, cycle_phase: str
) -> list[tuple[Participant, str]]:
    """
    The live roster this instant for a cycle at cycle_phase: every
    active, non-SPOC participant whose program_phase includes that
    phase (see _participant_matches_cycle_phase), joined to their
    company's display name. Shared by every place a fresh snapshot
    version gets captured - a Cohort 6 Phase 1 cycle only ever
    gets Phase 1 / Phase 1+2 people, and a Phase 2 cycle only ever
    gets Phase 2 / Phase 1+2 people, never each other's
    phase-exclusive participants.
    """

    # roster_order.is_(None) sorts False (0) before True (1), so
    # anyone with a value comes first, in that order; anyone without
    # one (a new hire added after the roster_order backfill) falls
    # to the end, in a stable id order - never interleaved with the
    # ordered rows. Without this, a plain unordered SELECT is free to
    # return rows in whatever order Postgres feels like on a given
    # run - see roster_order's own docstring on Participant.
    rows = session.execute(
        select(Participant, Company.name)
        .join(Company, Participant.company_id == Company.id)
        .where(Participant.is_active == True, Participant.is_spoc == False)  # noqa: E712
        .order_by(
            Participant.roster_order.is_(None), Participant.roster_order,
            Participant.id,
        )
    ).all()

    matched = []
    missing_phase = 0

    for participant, company_name in rows:

        if not participant.program_phase:
            missing_phase += 1

        if _participant_matches_cycle_phase(participant.program_phase, cycle_phase):
            matched.append((participant, company_name))

    if missing_phase:
        Logger.warning(
            f"Snapshot for phase {cycle_phase!r}: {missing_phase} active "
            f"participant(s) have no program_phase set and were included "
            f"anyway - their phase should be filled in."
        )

    return matched


def get_current_snapshot_rows(
    session: Session, reporting_cycle_id: int
) -> list[ReportingCycleParticipant]:
    """
    Reads whatever is CURRENTLY authoritative for this cycle -
    empty for "none" (grandfathered, or not yet captured) and for
    "invalidated" (the old rows still exist in the table, but are
    deliberately not returned here: they are no longer trusted,
    and returning them would be exactly the silent reuse this
    feature exists to prevent). Only "frozen" ever returns rows,
    scoped to latest_snapshot_version specifically - not just "any
    row for this cycle", since invalidated versions' rows are still
    sitting in the same table.
    """

    cycle = session.get(ReportingCycle, reporting_cycle_id)

    if cycle is None or cycle.snapshot_status != "frozen":
        return []

    # Joined to the LIVE Participant row only for its roster_order -
    # a rendering/sort concern, not one of the frozen historical
    # fields (name/email/company_name/program_phase all still come
    # from the snapshot row itself, untouched). Same ordering rule as
    # _company_roster_rows(): a value sorts before NULL, then
    # ascending, ties/NULLs broken by participant_id.
    return list(session.execute(
        select(ReportingCycleParticipant)
        .join(
            Participant,
            ReportingCycleParticipant.participant_id == Participant.id,
        )
        .where(
            ReportingCycleParticipant.reporting_cycle_id == reporting_cycle_id,
            ReportingCycleParticipant.snapshot_version == cycle.latest_snapshot_version,
        )
        .order_by(
            Participant.roster_order.is_(None), Participant.roster_order,
            ReportingCycleParticipant.participant_id,
        )
    ).scalars().all())


def capture_snapshot(
    session: Session, reporting_cycle_id: int
) -> list[ReportingCycleParticipant]:
    """
    The AUTOMATIC capture path - called once, by the live pipeline,
    the first time a file is processed for a genuinely new cycle
    (see main.py's is_new_cycle gate). Idempotent for a "frozen"
    cycle (returns the existing current version unchanged, no
    matter how many more times it's called). Refuses outright for
    an "invalidated" cycle - see SnapshotInvalidatedError; this
    function NEVER transitions a cycle out of "invalidated". A
    "none" cycle gets its first version (v1) captured and frozen.
    """

    cycle = session.get(ReportingCycle, reporting_cycle_id)

    if cycle.snapshot_status == "frozen":
        return get_current_snapshot_rows(session, reporting_cycle_id)

    if cycle.snapshot_status == "invalidated":
        raise SnapshotInvalidatedError(
            f"Reporting cycle {reporting_cycle_id}'s snapshot was reset and "
            f"has not been replaced yet - capture_replacement_snapshot() "
            f"must be called explicitly before this cycle can be used again."
        )

    # snapshot_status == "none" - first-ever capture for this cycle.
    roster = _company_roster_rows(session, cycle.phase)

    snapshot_rows = [
        ReportingCycleParticipant(
            reporting_cycle_id=reporting_cycle_id,
            participant_id=participant.id,
            name=participant.name,
            email=participant.email,
            company_id=participant.company_id,
            company_name=company_name,
            program_phase=participant.program_phase,
            snapshot_version=1,
        )
        for participant, company_name in roster
    ]

    session.add_all(snapshot_rows)

    cycle.snapshot_status = "frozen"
    cycle.latest_snapshot_version = 1

    session.add(ReportingCycleSnapshotEvent(
        reporting_cycle_id=reporting_cycle_id,
        event_type="captured",
        snapshot_version=1,
        actor=SYSTEM_ACTOR,
        reason=None,
        participant_count=len(snapshot_rows),
    ))

    session.commit()

    Logger.success(
        f"Captured roster snapshot for reporting_cycle_id="
        f"{reporting_cycle_id}: {len(snapshot_rows)} participants"
    )

    return snapshot_rows


def reset_snapshot(
    session: Session, reporting_cycle_id: int, actor: str, reason: str
) -> None:
    """
    The admin-only "this snapshot was captured wrong" escape
    hatch. Marks the current frozen snapshot invalidated and
    records why - does NOT delete or modify the
    ReportingCycleParticipant rows themselves, which stay exactly
    as they were captured as the historical record of what that
    version actually contained. Does NOT capture a replacement -
    that's capture_replacement_snapshot()'s job, called separately
    and explicitly, so an admin can review/correct the live roster
    in between if needed.

    Valid only FROM "frozen". Raises NoSnapshotToResetError for a
    grandfathered/never-captured cycle (nothing to reset) and
    SnapshotAlreadyInvalidatedError if it's already invalidated
    (a duplicate attempt, e.g. a double-click or two admins
    racing - rejected rather than silently recorded twice).

    The status flip uses a conditional UPDATE ... WHERE status =
    'frozen' rather than a plain read-then-write, so two
    concurrent reset attempts can't both believe they succeeded:
    only one UPDATE actually matches and takes effect, and the
    other sees rowcount 0 and raises instead of double-processing.
    """

    cycle = session.get(ReportingCycle, reporting_cycle_id)

    if cycle is None:
        raise ValueError(f"No reporting cycle with id {reporting_cycle_id}")

    if cycle.snapshot_status == "none":
        raise NoSnapshotToResetError(
            f"Reporting cycle {reporting_cycle_id} has no snapshot to reset - "
            f"it's either a grandfathered pre-feature cycle or has never been "
            f"captured yet."
        )

    if cycle.snapshot_status == "invalidated":
        raise SnapshotAlreadyInvalidatedError(
            f"Reporting cycle {reporting_cycle_id}'s snapshot is already "
            f"invalidated - awaiting a replacement capture."
        )

    invalidated_version = cycle.latest_snapshot_version

    result = session.execute(
        update(ReportingCycle)
        .where(
            ReportingCycle.id == reporting_cycle_id,
            ReportingCycle.snapshot_status == "frozen",
        )
        .values(snapshot_status="invalidated")
    )

    if result.rowcount == 0:
        raise SnapshotAlreadyInvalidatedError(
            f"Reporting cycle {reporting_cycle_id}'s snapshot was reset by "
            f"someone else just now."
        )

    participant_count = session.execute(
        select(ReportingCycleParticipant).where(
            ReportingCycleParticipant.reporting_cycle_id == reporting_cycle_id,
            ReportingCycleParticipant.snapshot_version == invalidated_version,
        )
    ).scalars().all()

    session.add(ReportingCycleSnapshotEvent(
        reporting_cycle_id=reporting_cycle_id,
        event_type="reset",
        snapshot_version=invalidated_version,
        actor=actor,
        reason=reason,
        participant_count=len(participant_count),
    ))

    session.commit()

    Logger.warning(
        f"Snapshot reset for reporting_cycle_id={reporting_cycle_id} "
        f"(was v{invalidated_version}, {len(participant_count)} participants) "
        f"by {actor}: {reason}"
    )


def capture_replacement_snapshot(
    session: Session, reporting_cycle_id: int, actor: str
) -> list[ReportingCycleParticipant]:
    """
    The admin-only "capture the corrected snapshot now" action -
    the second, separate half of the reset/replace workflow. Valid
    only FROM "invalidated". Raises SnapshotNotInvalidatedError
    otherwise (covers both "frozen" - nothing to replace - and
    "none" - not this function's job, see capture_snapshot).

    Captures a brand new version (old version + 1) from the live
    roster at THIS moment - never touches the old version's rows,
    which stay in the table as the historical record of the
    invalidated snapshot.

    Same conditional-UPDATE concurrency pattern as reset_snapshot():
    only one of two concurrent replacement attempts can win the
    "WHERE status = 'invalidated'" transition; the other gets
    SnapshotNotInvalidatedError instead of creating a second,
    competing "current" version.
    """

    cycle = session.get(ReportingCycle, reporting_cycle_id)

    if cycle is None:
        raise ValueError(f"No reporting cycle with id {reporting_cycle_id}")

    if cycle.snapshot_status != "invalidated":
        raise SnapshotNotInvalidatedError(
            f"Reporting cycle {reporting_cycle_id}'s snapshot is "
            f"'{cycle.snapshot_status}', not invalidated - there's nothing to "
            f"replace. Use reset_snapshot() first if it needs correcting."
        )

    new_version = cycle.latest_snapshot_version + 1

    result = session.execute(
        update(ReportingCycle)
        .where(
            ReportingCycle.id == reporting_cycle_id,
            ReportingCycle.snapshot_status == "invalidated",
        )
        .values(snapshot_status="frozen", latest_snapshot_version=new_version)
    )

    if result.rowcount == 0:
        raise SnapshotNotInvalidatedError(
            f"Reporting cycle {reporting_cycle_id}'s snapshot was already "
            f"replaced by someone else just now."
        )

    roster = _company_roster_rows(session, cycle.phase)

    snapshot_rows = [
        ReportingCycleParticipant(
            reporting_cycle_id=reporting_cycle_id,
            participant_id=participant.id,
            name=participant.name,
            email=participant.email,
            company_id=participant.company_id,
            company_name=company_name,
            program_phase=participant.program_phase,
            snapshot_version=new_version,
        )
        for participant, company_name in roster
    ]

    session.add_all(snapshot_rows)

    session.add(ReportingCycleSnapshotEvent(
        reporting_cycle_id=reporting_cycle_id,
        event_type="captured",
        snapshot_version=new_version,
        actor=actor,
        reason=None,
        participant_count=len(snapshot_rows),
    ))

    session.commit()

    Logger.success(
        f"Captured replacement snapshot v{new_version} for "
        f"reporting_cycle_id={reporting_cycle_id}: {len(snapshot_rows)} "
        f"participants (by {actor})"
    )

    return snapshot_rows


def list_snapshot_events(
    session: Session, reporting_cycle_id: int
) -> list[ReportingCycleSnapshotEvent]:
    """Full capture/reset history for a cycle, newest first - backs
    the audit trail the UI shows under "Snapshot history"."""

    return list(session.execute(
        select(ReportingCycleSnapshotEvent)
        .where(ReportingCycleSnapshotEvent.reporting_cycle_id == reporting_cycle_id)
        .order_by(ReportingCycleSnapshotEvent.created_at.desc())
    ).scalars().all())


def resolve_patch_email(
    session: Session, reporting_cycle_id: int, participant: Participant
) -> str:
    """
    Which email a single-cell patch (reconciliation approve, see
    lr/exporters/learning_report.py:patch_participant_cell) should
    look a participant up by in a given cycle's workbook: the
    cycle's OWN current frozen snapshot email if one exists, since
    that - not the participant's current live email - is what's
    actually sitting in that cycle's Email ID column. Falls back
    to the live Participant.email for a cycle with no CURRENT
    snapshot (grandfathered, or invalidated awaiting replacement) -
    the same safe, already-tolerant behavior patch_participant_cell
    has always had for a mismatch (a KeyError, caught and turned
    into a warning, not a wrong write).
    """

    snapshot_row = None
    cycle = session.get(ReportingCycle, reporting_cycle_id)

    if cycle is not None and cycle.snapshot_status == "frozen":
        snapshot_row = session.execute(
            select(ReportingCycleParticipant).where(
                ReportingCycleParticipant.reporting_cycle_id == reporting_cycle_id,
                ReportingCycleParticipant.participant_id == participant.id,
                ReportingCycleParticipant.snapshot_version == cycle.latest_snapshot_version,
            )
        ).scalar_one_or_none()

    return snapshot_row.email if snapshot_row else participant.email
