import calendar
from pathlib import Path

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from config.settings import MASTER_DIR, OUTPUT_DIR
from lr.db.models import ReportingCycle, ReportingCycleParticipant
from lr.db.roster_snapshot import (
    SnapshotLifecycleError,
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

    # Month is stored as its name, so sorting the column itself gave
    # August, July, June, October, September. Newest first.
    month_number = case(
        *(
            (func.lower(func.trim(ReportingCycle.month)) == name.lower(), number)
            for number, name in enumerate(calendar.month_name)
            if name
        ),
        else_=0,
    )

    cycles = db.execute(
        select(ReportingCycle)
        .order_by(
            ReportingCycle.year.desc(),
            month_number.desc(),
            ReportingCycle.cohort,
            ReportingCycle.phase,
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).scalars().all()

    counts = _snapshot_counts(db, cycles)

    items = [_cycle_dict(cycle, counts.get(cycle.id, 0)) for cycle in cycles]

    return items, total


def get_reporting_cycle(db: Session, cycle_id: int):

    cycle = db.get(ReportingCycle, cycle_id)

    if cycle is None:
        return None

    return _cycle_dict(cycle, _snapshot_counts(db, [cycle]).get(cycle.id, 0))


def get_reporting_cycle_orm(db: Session, cycle_id: int) -> ReportingCycle | None:
    """
    Returns the raw ORM row rather than the dict shape above - for
    callers (the download route, the snapshot reset/replace routes)
    that need to act on the cycle itself, not just render it.
    """

    return db.get(ReportingCycle, cycle_id)


def _snapshot_counts(
    db: Session, cycles: list[ReportingCycle]
) -> dict[int, int]:
    """
    Roster size for every frozen cycle in ONE query rather than one
    per cycle.

    Each cycle is counted against its OWN latest_snapshot_version,
    not a shared one, so this can't be a plain IN over cycle ids -
    it's an (id, version) pair per cycle, OR'd together. Same
    scoping as get_current_snapshot_rows(): an invalidated cycle's
    older rows are still in the table and must not be counted as
    if they were the authoritative roster.
    """

    frozen = [cycle for cycle in cycles if cycle.snapshot_status == "frozen"]

    if not frozen:
        return {}

    rows = db.execute(
        select(
            ReportingCycleParticipant.reporting_cycle_id,
            func.count().label("participants"),
        )
        .where(
            or_(
                *[
                    and_(
                        ReportingCycleParticipant.reporting_cycle_id == cycle.id,
                        ReportingCycleParticipant.snapshot_version
                        == cycle.latest_snapshot_version,
                    )
                    for cycle in frozen
                ]
            )
        )
        .group_by(ReportingCycleParticipant.reporting_cycle_id)
    ).all()

    return {row.reporting_cycle_id: int(row.participants) for row in rows}


def _cycle_dict(cycle: ReportingCycle, participant_count: int = 0) -> dict:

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
    snapshot and stored AttendanceRecord rows, pointed at the real
    output directory and the same slim template main.py itself
    builds/reuses. All business logic lives in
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


class ReportUnavailableError(Exception):
    """A cycle's report isn't on disk and can't be rebuilt. The
    message says why, for the person trying to download it."""


def report_file_for_download(db: Session, cycle: ReportingCycle) -> Path:
    """
    The cycle's report on disk, rebuilt from the database first if
    it's missing. Render's disk is wiped on every deploy, so after
    one every report is missing until something writes it again -
    and a download is when it's needed.

    Only a cycle with a frozen roster snapshot (every cycle since
    September 2026) can be rebuilt; the grandfathered June-August
    2026 cycles have nothing to rebuild from. Raises
    ReportUnavailableError, with a message the Reports page shows,
    when the report can't be served.
    """

    if not cycle.output_filename:
        raise ReportUnavailableError(
            "No report has been generated for this cycle yet"
        )

    # OUTPUT_DIR-relative only - output_filename is always generated
    # by LearningReport.build_output_filename() as a plain sanitized
    # filename, never a path, but resolving against OUTPUT_DIR and
    # refusing anything that escapes it means a corrupted value
    # can't be used to read (or write) an arbitrary file.
    file_path = (OUTPUT_DIR / cycle.output_filename).resolve()

    if OUTPUT_DIR.resolve() not in file_path.parents:
        raise ReportUnavailableError("Report file not found on disk")

    if file_path.is_file():
        return file_path

    if cycle.snapshot_status != "frozen":
        raise ReportUnavailableError(
            f"The {cycle.month} {cycle.year} report isn't on the server any "
            f"more (it's cleared on every deploy), and this month was "
            f"processed before roster snapshots existed, so it can't be "
            f"rebuilt from the database. Use a saved copy, or upload the "
            f"month's files again."
        )

    try:
        regenerate_cycle_report(db, cycle.id)
    except (ValueError, SnapshotLifecycleError) as exc:
        raise ReportUnavailableError(
            f"The report isn't on the server any more and couldn't be "
            f"rebuilt: {exc}"
        )

    return file_path
