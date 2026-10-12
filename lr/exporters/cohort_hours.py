"""
=========================================================
Learning Report Automation

Module:
    cohort_hours.py

Purpose:
    The "Total Cohort Hours" column: a participant's hours across
    every earlier month of the same cohort AND phase, plus this
    month's live Total hours cell.

    Earlier months come from the database, never from old report
    files, and are added month by month the way the reports showed
    them - each month's minutes summed and rounded to hours first
    (Excel's ROUND), then the monthly hours added together - so the
    total matches adding up the old reports by hand.

    "Earlier" is relative to the cycle being generated, not to
    today: regenerating August later still totals June-August.

    Participants are matched across months by participant_id. An
    ID correction is forward-only (old cycles keep the old ID), so
    hours recorded under a since-replaced record aren't carried
    over.

Author:
    Krishna Sharma
=========================================================
"""

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from lr.core.logger import Logger
from lr.db.models import AttendanceRecord, Participant, ReportingCycle, Technology
from lr.db.roster_snapshot import get_current_snapshot_rows
from lr.reports.company_report import CompanyReport, normalize_text

_MONTH_NUMBERS = {
    name: number
    for number, name in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun",
         "jul", "aug", "sep", "oct", "nov", "dec"],
        start=1,
    )
}

# The values written into a report cell as text, which the sheet's
# SUM() skips - so they never counted toward that month's hours.
_EXCLUDED_STATUSES = {"Ignored", "Review"}


def month_number(month) -> int | None:
    return _MONTH_NUMBERS.get(normalize_text(month)[:3])


def cycle_period(cycle: ReportingCycle) -> tuple[int, int] | None:

    month = month_number(cycle.month)

    try:
        year = int(str(cycle.year).strip())
    except ValueError:
        return None

    if month is None:
        return None

    return year, month


def hours_from_minutes(minutes: int) -> int:
    # Excel's ROUND(x/60, 0) rounds halves away from zero; Python's
    # round() rounds them to even (round(2.5) == 2, Excel says 3).
    return (int(minutes) + 30) // 60


def earlier_cycles(session: Session, cycle: ReportingCycle) -> list[ReportingCycle]:
    """
    Every other cycle of this cycle's cohort and phase that falls in
    an earlier month. Raises ValueError if this cycle's own month or
    year can't be read.
    """

    current = cycle_period(cycle)

    if current is None:
        raise ValueError(
            f"can't read month/year '{cycle.month} {cycle.year}' of "
            f"reporting cycle {cycle.id}"
        )

    earlier = []

    for other in session.execute(
        select(ReportingCycle).where(ReportingCycle.id != cycle.id)
    ).scalars():

        if (
            normalize_text(other.cohort) != normalize_text(cycle.cohort)
            or normalize_text(other.phase) != normalize_text(cycle.phase)
        ):
            continue

        period = cycle_period(other)

        if period is None:
            Logger.warning(
                f"Total Cohort Hours: skipping reporting cycle {other.id} "
                f"('{other.month} {other.year}') - can't read its month/year, "
                f"so its hours are NOT included."
            )
            continue

        if period < current:
            earlier.append(other)

    return earlier


def earlier_hours_by_participant(
    session: Session, cycle: ReportingCycle
) -> dict[int, int]:
    """
    participant_id -> hours across every earlier cycle, each cycle
    rounded on its own before being added.

    A backfilled record (raw_minutes_is_exact False) already holds
    the capped value its report showed, so it's used as-is - re-capping
    it would apply today's cap to a month reported under an older one
    (PLS/Role Model moved from 120 to 110). A live record holds raw
    minutes, so the technology's cap is applied, as the report did.
    """

    cycle_ids = [other.id for other in earlier_cycles(session, cycle)]

    if not cycle_ids:
        return {}

    minutes = defaultdict(int)

    for record, max_minutes in session.execute(
        select(AttendanceRecord, Technology.max_minutes)
        .join(Technology, AttendanceRecord.technology_id == Technology.id)
        .where(AttendanceRecord.reporting_cycle_id.in_(cycle_ids))
    ).all():

        if record.status in _EXCLUDED_STATUSES:
            continue

        value = record.raw_minutes or 0

        if record.raw_minutes_is_exact:
            value = CompanyReport.apply_cap(value, max_minutes)

        minutes[(record.reporting_cycle_id, record.participant_id)] += value

    hours = defaultdict(int)

    for (_, participant_id), total in minutes.items():
        hours[participant_id] += hours_from_minutes(total)

    return dict(hours)


def _participant_ids_by_email(session: Session, reporting_cycle_id: int) -> dict:
    """
    Report rows are keyed by email. The cycle's snapshot says who each
    row's email belonged to at the time; the live roster covers a
    cycle with no snapshot (the grandfathered months).
    """

    mapping = {
        email.strip().lower(): participant_id
        for participant_id, email in session.execute(
            select(Participant.id, Participant.email)
        ).all()
        if email
    }

    for row in get_current_snapshot_rows(session, reporting_cycle_id):
        if row.email:
            mapping[row.email.strip().lower()] = row.participant_id

    return mapping


def apply_cohort_hours(workbook, session: Session, reporting_cycle_id: int) -> dict:
    """
    Writes Total Cohort Hours onto every company sheet in workbook.
    Never fails the report over it: if this cycle's month can't be
    read, the column is left out and a warning logged.
    """

    cycle = session.get(ReportingCycle, reporting_cycle_id)

    if cycle is None:
        raise ValueError(f"Reporting cycle {reporting_cycle_id} not found")

    try:
        earlier_by_participant = earlier_hours_by_participant(session, cycle)
    except ValueError as exc:
        Logger.warning(f"Total Cohort Hours not written: {exc}")
        return {"written": False, "unmatched_emails": []}

    earlier_by_email = {
        email: earlier_by_participant.get(participant_id, 0)
        for email, participant_id in _participant_ids_by_email(
            session, reporting_cycle_id
        ).items()
    }

    unmatched = set()

    for worksheet in workbook.worksheets:

        if not CompanyReport.is_valid_company_sheet(worksheet):
            continue

        unmatched |= CompanyReport.write_cohort_hours(worksheet, earlier_by_email)

    if unmatched:
        Logger.warning(
            f"Total Cohort Hours: {len(unmatched)} report row(s) match no "
            f"participant record, so only this month's hours are counted: "
            f"{', '.join(sorted(unmatched))}"
        )

    return {"written": True, "unmatched_emails": sorted(unmatched)}
