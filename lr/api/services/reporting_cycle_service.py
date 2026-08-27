from sqlalchemy import select, func
from sqlalchemy.orm import Session

from lr.db.models import ReportingCycle, ReportingCycleParticipant
from lr.db.roster_snapshot import (
    capture_replacement_snapshot,
    list_snapshot_events,
    reset_snapshot,
)


def list_reporting_cycles(db: Session, page: int, page_size: int):

    total = db.execute(
        select(func.count()).select_from(ReportingCycle)
    ).scalar_one()

    cycles = db.execute(
        select(ReportingCycle)
        .order_by(ReportingCycle.year, ReportingCycle.month)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).scalars().all()

    items = [_cycle_dict(db, cycle) for cycle in cycles]

    return items, total


def get_reporting_cycle(db: Session, cycle_id: int):

    cycle = db.get(ReportingCycle, cycle_id)

    if cycle is None:
        return None

    return _cycle_dict(db, cycle)


def get_reporting_cycle_orm(db: Session, cycle_id: int) -> ReportingCycle | None:
    """
    Returns the raw ORM row rather than the dict shape above - for
    callers (the download route, the snapshot reset/replace routes)
    that need to act on the cycle itself, not just render it.
    """

    return db.get(ReportingCycle, cycle_id)


def _cycle_dict(db: Session, cycle: ReportingCycle) -> dict:

    # Scoped to the CURRENT version specifically (matching
    # get_current_snapshot_rows()'s own logic) - an invalidated
    # cycle's old rows are still in the table but must not be
    # counted as if they were the authoritative roster.
    participant_count = 0

    if cycle.snapshot_status == "frozen":
        participant_count = db.execute(
            select(func.count())
            .select_from(ReportingCycleParticipant)
            .where(
                ReportingCycleParticipant.reporting_cycle_id == cycle.id,
                ReportingCycleParticipant.snapshot_version == cycle.latest_snapshot_version,
            )
        ).scalar_one()

    return {
        "id": cycle.id,
        "cohort": cycle.cohort,
        "phase": cycle.phase,
        "month": cycle.month,
        "year": cycle.year,
        "output_filename": cycle.output_filename,
        "snapshot_status": cycle.snapshot_status,
        "snapshot_version": cycle.latest_snapshot_version,
        "snapshot_participant_count": participant_count,
    }


def reset_cycle_snapshot(db: Session, cycle_id: int, actor: str, reason: str) -> None:
    reset_snapshot(db, cycle_id, actor, reason)


def capture_cycle_replacement_snapshot(db: Session, cycle_id: int, actor: str) -> int:
    """Returns the new snapshot's participant count."""
    rows = capture_replacement_snapshot(db, cycle_id, actor)
    return len(rows)


def list_cycle_snapshot_events(db: Session, cycle_id: int):
    return list_snapshot_events(db, cycle_id)
