from sqlalchemy import select, func
from sqlalchemy.orm import Session

from config.settings import MASTER_DIR, OUTPUT_DIR
from lr.db.models import ReportingCycle, ReportingCycleParticipant
from lr.db.roster_snapshot import (
    capture_replacement_snapshot,
    list_snapshot_events,
    reset_snapshot,
)
from lr.exporters.snapshot_report import (
    ensure_slim_template,
    regenerate_cycle as _regenerate_cycle,
)

# Same source/dest pair main.py's live pipeline builds/reuses (see
# main.py STEP 9) - Regenerate must rebuild against the identical
# layout-only template a fresh file would have generated from,
# never a separate copy of its own.
_SLIM_TEMPLATE_SOURCE = MASTER_DIR / "Company_Layout_Template.xlsx"
_SLIM_TEMPLATE_PATH = MASTER_DIR / "Company_Layout_Template.slim.xlsx"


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


def regenerate_cycle_report(db: Session, cycle_id: int) -> dict:
    """
    Rebuilds this cycle's workbook from its current frozen
    snapshot and stored AttendanceRecord rows - the production
    counterpart of beta_report_service.regenerate(), pointed at
    the real output directory and the same slim template main.py
    itself builds/reuses. All business logic lives in
    lr.exporters.snapshot_report.regenerate_cycle(); this only
    resolves the real file paths it needs.

    Raises ValueError if this cycle has never been generated at
    all (no output_filename yet - there's no established output
    path to rebuild), and everything regenerate_cycle() itself
    raises for an invalidated or never-captured snapshot (see its
    docstring - a "none" cycle, grandfathered or not, is refused
    the same way).
    """

    cycle = db.get(ReportingCycle, cycle_id)

    if cycle is None:
        raise ValueError(f"Reporting cycle {cycle_id} not found")

    if not cycle.output_filename:
        raise ValueError(
            "This cycle has never been generated - Regenerate has nothing "
            "to rebuild yet."
        )

    output_path = OUTPUT_DIR / cycle.output_filename
    slim_path = ensure_slim_template(_SLIM_TEMPLATE_SOURCE, _SLIM_TEMPLATE_PATH)

    return _regenerate_cycle(db, cycle_id, slim_path, output_path)
