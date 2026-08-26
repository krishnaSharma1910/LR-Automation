"""
=========================================================
Learning Report Automation

Module:
    roster_snapshot.py

Purpose:
    Captures a reporting cycle's frozen roster snapshot (see
    ROSTER_SNAPSHOTS.md) - one ReportingCycleParticipant row per
    active, non-SPOC participant, taken once and never silently
    recomputed.

    Deliberately NOT wired into the live pipeline yet
    (write_path.get_or_create_reporting_cycle / main.py). Per
    ROSTER_SNAPSHOTS.md's ground rules, new pipeline logic is
    proven against the sandbox first; nothing today reads
    ReportingCycleParticipant, so wiring capture into the real
    upload path now would mean writing rows into the production
    database on every real file upload for a mechanism that
    isn't finished or consumed yet. That wiring is Phase 2's job,
    once generation actually reads from this table - see
    ROSTER_SNAPSHOTS.md's "Decisions made" and Phase 2 checklist.
    Until then this module is exercised directly, against the
    sandbox, via tests/test_roster_snapshot.py.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from lr.core.logger import Logger
from lr.db.models import (
    Company,
    Participant,
    ReportingCycleParticipant,
)


def capture_snapshot(
    session: Session, reporting_cycle_id: int
) -> list[ReportingCycleParticipant]:
    """
    Idempotent: if this cycle already has any
    ReportingCycleParticipant rows, they're returned unchanged -
    a snapshot is captured once per cycle, ever, no matter how
    many more times a file is processed for it afterward (see
    ROSTER_SNAPSHOTS.md ground rule 4). Callers don't need to
    know whether this is the first call for a cycle or the
    hundredth; this function decides that itself.

    Snapshot membership is exactly "active, non-SPOC participant,
    right now" - SPOCs are excluded the same way
    Company_Layout_Template.xlsx's rows already exclude them
    today. Fields are copied (not referenced) from Participant/
    Company at the moment of the call, so a later edit to that
    participant's name/email/company, or a deactivation, can
    never retroactively change what this cycle's snapshot says -
    only a fresh capture_snapshot() call for a DIFFERENT,
    not-yet-captured cycle ever sees the updated Participant row.

    Commits. Callers are expected to call this with the same
    session they used to look up/create the ReportingCycle, so
    the cycle's existence and its snapshot are captured
    consistently.
    """

    existing = session.execute(
        select(ReportingCycleParticipant).where(
            ReportingCycleParticipant.reporting_cycle_id == reporting_cycle_id
        )
    ).scalars().all()

    if existing:
        return list(existing)

    roster = session.execute(
        select(Participant, Company.name)
        .join(Company, Participant.company_id == Company.id)
        .where(Participant.is_active == True, Participant.is_spoc == False)  # noqa: E712
    ).all()

    snapshot_rows = [
        ReportingCycleParticipant(
            reporting_cycle_id=reporting_cycle_id,
            participant_id=participant.id,
            name=participant.name,
            email=participant.email,
            company_id=participant.company_id,
            company_name=company_name,
            program_phase=participant.program_phase,
        )
        for participant, company_name in roster
    ]

    session.add_all(snapshot_rows)
    session.commit()

    Logger.success(
        f"Captured roster snapshot for reporting_cycle_id="
        f"{reporting_cycle_id}: {len(snapshot_rows)} participants"
    )

    return snapshot_rows


def resolve_patch_email(
    session: Session, reporting_cycle_id: int, participant: Participant
) -> str:
    """
    Which email a single-cell patch (reconciliation approve, see
    lr/exporters/learning_report.py:patch_participant_cell) should
    look a participant up by in a given cycle's workbook: the
    cycle's OWN frozen snapshot email if one was captured, since
    that - not the participant's current live email - is what's
    actually sitting in that cycle's Email ID column. Falls back
    to the live Participant.email for a cycle that predates this
    feature (no snapshot row exists at all - e.g. the grandfathered
    June/July/August 2026 cycles), where the live email has always
    been correct because a real email edit has never happened.

    Not yet called from the live reconciliation approve path
    (lr/api/services/reconciliation_service.py) - see
    ROSTER_SNAPSHOTS.md's Open Items. Wiring it in only matters
    once real cycles actually have snapshots, which starts at
    Phase 5 cutover.
    """

    snapshot_row = session.execute(
        select(ReportingCycleParticipant).where(
            ReportingCycleParticipant.reporting_cycle_id == reporting_cycle_id,
            ReportingCycleParticipant.participant_id == participant.id,
        )
    ).scalar_one_or_none()

    return snapshot_row.email if snapshot_row else participant.email
