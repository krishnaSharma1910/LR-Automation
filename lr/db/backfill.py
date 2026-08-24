"""
=========================================================
Learning Report Automation

Module:
    backfill.py

Purpose:
    One-time load of historical attendance from the three
    already-completed output workbooks (June/July/August) into
    the database, so the database starts out matching reality
    instead of empty.

    Companies, technologies, participants, and reconciliation
    mappings are NOT seeded directly here anymore - that's
    lr/db/roster_sync.py's job, because those need to be safely
    re-runnable as the roster changes over time, not a one-shot
    insert that crashes the second time it's run. This module
    calls that same sync first, then does the part that
    genuinely is one-time: reading the three historical
    workbooks' cells directly.

    Source of truth for each entity:

    - companies / technologies / technology_aliases /
      participants / reconciliation_mappings: see
      lr/db/roster_sync.py.

    - reporting_cycles and attendance_records come from the
      three already-completed output workbooks, read directly
      from their cells using CompanyReport's own header/row-
      detection logic (the same functions the live pipeline
      uses to WRITE those cells), so backfill reads the
      workbook exactly the way the pipeline understands its own
      layout. Safe to re-run: a workbook whose reporting cycle
      is already in the database is skipped rather than
      re-processed (new cycles going forward are handled by
      lr/db/write_path.py as they're processed, not by this
      module).

    - participants.program_phase is backfilled from those same
      workbooks too - it isn't in Participant_Master, but it's
      a stable per-participant value already sitting in every
      output workbook's "Program Phase" column. Only collected
      from workbooks being backfilled for the first time (see
      above).

    Known, accepted limitation: a cell showing "Ignored" or
    "Review" text has no recoverable numeric minutes - the
    real number was overwritten by that text when the workbook
    was generated. Backfilled records for those cells get
    raw_minutes=0 with the status preserved. This only affects
    SPOC / unresolved-review cases, which are excluded from
    tallies anyway, so it doesn't affect any total that matters.

Usage:
    python -m lr.db.backfill

Version:
    v2.0.0

Author:
    Krishna Sharma
=========================================================
"""

import re
from pathlib import Path

from sqlalchemy import select

from openpyxl import load_workbook

from config.settings import OUTPUT_DIR

from lr.core.logger import Logger
from lr.reports.company_report import CompanyReport, normalize_text
from lr.exporters.excel_styles import CORRECTED_FILL

from lr.db import roster_sync
from lr.db.session import get_session
from lr.db.models import (
    Participant,
    ReportingCycle,
    AttendanceRecord,
)


OUTPUT_FILENAME_PATTERN = re.compile(
    r"Learning_Report_Cohort(?P<cohort>[\w\-]+?)_"
    r"Phase(?P<phase>[\w\-]+?)_"
    r"(?P<month>[A-Za-z]+)(?P<year>\d+)\.xlsx"
)


# =========================================================
# Historical attendance, read from workbooks
# =========================================================

def _resolve_cell_status(value):
    """
    Maps a technology cell's literal value to (raw_minutes,
    status). See module docstring for the "Ignored"/"Review"
    limitation.
    """

    if value is None or (isinstance(value, str) and value.strip() == ""):
        return 0, "Absent"

    if isinstance(value, (int, float)):
        minutes = int(value)
        return minutes, ("Present" if minutes > 0 else "Absent")

    text = str(value).strip()

    if text == "Ignored":
        return 0, "Ignored"

    if text == "Review":
        return 0, "Review"

    return 0, "Absent"


def _is_corrected_fill(cell) -> bool:

    rgb = getattr(cell.fill.fgColor, "rgb", None)

    if not isinstance(rgb, str):
        return False

    return rgb.upper().endswith(CORRECTED_FILL.fgColor.rgb[-6:])


def _existing_reporting_cycle(session, cohort, phase, month, year):

    return session.execute(
        select(ReportingCycle).where(
            ReportingCycle.cohort == cohort,
            ReportingCycle.phase == phase,
            ReportingCycle.month == month,
            ReportingCycle.year == year,
        )
    ).scalar_one_or_none()


def backfill_workbook(
    session,
    workbook_path: Path,
    companies_by_worksheet: dict,
    technology_lookup: dict,
    participants_by_email: dict
):
    """
    Reads one output workbook and inserts one AttendanceRecord
    per (participant, technology) cell that has ever been
    written, plus collects each participant's Program Phase
    value.

    Returns (records_written, program_phase_by_email), or
    (0, {}) if this workbook's reporting cycle is already in the
    database - safe to call on every run() without re-doing (or
    duplicating) work already done.
    """

    match = OUTPUT_FILENAME_PATTERN.match(workbook_path.name)

    if match is None:
        raise ValueError(
            f"Could not parse reporting cycle from: {workbook_path.name}"
        )

    cohort = match.group("cohort")
    phase = match.group("phase")
    month = match.group("month")
    year = match.group("year")

    if _existing_reporting_cycle(session, cohort, phase, month, year):

        Logger.info(
            f"{workbook_path.name}: already backfilled - skipping"
        )

        return 0, {}

    cycle = ReportingCycle(
        cohort=cohort,
        phase=phase,
        month=month,
        year=year,
        output_filename=workbook_path.name
    )

    session.add(cycle)
    session.flush()

    Logger.info(
        f"Reading {workbook_path.name} "
        f"(Cohort {cohort}, Phase {phase}, {month} {year})"
    )

    workbook = load_workbook(workbook_path, data_only=False)

    records_written = 0
    unresolved_emails = set()
    program_phase_by_email = {}

    for sheet_name in workbook.sheetnames:

        company = companies_by_worksheet.get(sheet_name)

        if company is None:
            continue

        worksheet = workbook[sheet_name]

        if not CompanyReport.is_valid_company_sheet(worksheet):
            continue

        column_map = CompanyReport.get_column_mapping(worksheet)
        participant_rows = CompanyReport.get_participant_rows(
            worksheet, column_map
        )
        technology_columns = CompanyReport.get_technology_columns(worksheet)

        phase_column = column_map.get(normalize_text("Program Phase"))

        # Resolve each technology column's header to a known
        # Technology, once per sheet.
        column_to_technology = {}

        for column in technology_columns:

            header = worksheet.cell(row=1, column=column).value
            technology = technology_lookup.get(normalize_text(header))

            if technology is None:
                continue

            column_to_technology[column] = technology

        for email, row_number in participant_rows.items():

            participant = participants_by_email.get(email)

            if participant is None:
                unresolved_emails.add(email)
                continue

            if phase_column:

                phase_value = worksheet.cell(
                    row=row_number, column=phase_column
                ).value

                if phase_value:
                    program_phase_by_email[email] = str(phase_value).strip()

            for column, technology in column_to_technology.items():

                cell = worksheet.cell(row=row_number, column=column)

                raw_minutes, status = _resolve_cell_status(cell.value)

                session.add(
                    AttendanceRecord(
                        participant_id=participant.id,
                        technology_id=technology.id,
                        reporting_cycle_id=cycle.id,
                        raw_minutes=raw_minutes,
                        # This value came from a workbook cell,
                        # i.e. it's the already-capped number,
                        # not a true raw total - see the module
                        # docstring and lr/db/write_path.py.
                        raw_minutes_is_exact=False,
                        status=status,
                        is_corrected=_is_corrected_fill(cell)
                    )
                )

                records_written += 1

    session.flush()

    Logger.success(
        f"{workbook_path.name}: wrote {records_written} attendance "
        f"record(s)"
    )

    if unresolved_emails:
        Logger.warning(
            f"{workbook_path.name}: {len(unresolved_emails)} email(s) in "
            f"the workbook aren't in the current roster - skipped "
            f"(roster has likely changed since this workbook was "
            f"generated)"
        )

    return records_written, program_phase_by_email


# =========================================================
# Validation
# =========================================================

def validate_against_workbook(
    session, workbook_path: Path, companies_by_worksheet: dict
) -> bool:
    """
    Independently re-reads the workbook's technology cells
    (not the cached formula result) and compares SUM(cell
    values) against SUM(raw_minutes) now sitting in the
    database for that company/technology/cycle. Catches
    column/row-alignment bugs in the backfill logic itself, not
    just typos.
    """

    from sqlalchemy import func
    from lr.db.models import Technology, TechnologyAlias

    match = OUTPUT_FILENAME_PATTERN.match(workbook_path.name)

    cycle = _existing_reporting_cycle(
        session,
        match.group("cohort"),
        match.group("phase"),
        match.group("month"),
        match.group("year"),
    )

    if cycle is None:
        Logger.warning(
            f"{workbook_path.name}: no reporting cycle in the database - "
            f"nothing to validate"
        )
        return True

    workbook = load_workbook(workbook_path, data_only=False)

    mismatches = 0
    checked = 0

    for sheet_name in workbook.sheetnames:

        company = companies_by_worksheet.get(sheet_name)

        if company is None:
            continue

        worksheet = workbook[sheet_name]

        if not CompanyReport.is_valid_company_sheet(worksheet):
            continue

        column_map = CompanyReport.get_column_mapping(worksheet)
        participant_rows = CompanyReport.get_participant_rows(
            worksheet, column_map
        )
        technology_columns = CompanyReport.get_technology_columns(worksheet)

        for column in technology_columns:

            header = worksheet.cell(row=1, column=column).value
            technology = session.execute(
                select(Technology).where(
                    Technology.name == header
                )
            ).scalar_one_or_none()

            if technology is None:
                # alias header (e.g. "Role Model") - resolve via
                # the alias table instead
                alias = session.execute(
                    select(TechnologyAlias).where(
                        TechnologyAlias.alias_name == header
                    )
                ).scalar_one_or_none()

                if alias is None:
                    continue

                technology = alias.technology

            workbook_total = sum(
                worksheet.cell(row=row_number, column=column).value
                for row_number in participant_rows.values()
                if isinstance(
                    worksheet.cell(row=row_number, column=column).value,
                    (int, float)
                )
            )

            # Compare against the REPORTED (capped) total, not
            # raw_minutes directly - raw_minutes now legitimately
            # holds the uncapped duration (see lr/db/models.py),
            # which can be higher than what the workbook shows
            # for anyone the cap actually bound. Capping doesn't
            # distribute over SUM, so each record is capped
            # individually before summing, matching exactly what
            # CompanyReport.resolve_attendance() does per cell.
            raw_values = session.execute(
                select(AttendanceRecord.raw_minutes)
                .join(Participant)
                .where(
                    Participant.company_id == company.id,
                    AttendanceRecord.technology_id == technology.id,
                    AttendanceRecord.reporting_cycle_id == cycle.id,
                )
            ).scalars().all()

            db_total = sum(
                min(value, technology.max_minutes)
                if technology.max_minutes is not None else value
                for value in raw_values
            )

            checked += 1

            if workbook_total != db_total:

                mismatches += 1

                Logger.error(
                    f"MISMATCH {workbook_path.name} / {sheet_name} / "
                    f"{header}: workbook={workbook_total} db={db_total}"
                )

    if mismatches == 0:
        Logger.success(
            f"{workbook_path.name}: validated {checked} company/technology "
            f"totals - all match"
        )
    else:
        Logger.error(
            f"{workbook_path.name}: {mismatches}/{checked} totals did NOT "
            f"match"
        )

    return mismatches == 0


# =========================================================
# Orchestration
# =========================================================

def run():

    session = get_session()

    Logger.info(
        "Step 1/3 - Syncing roster "
        "(companies/technologies/participants/reconciliation)"
    )

    sync_result = roster_sync.sync_roster(session)

    companies_by_worksheet = {
        company.worksheet_name: company
        for company in sync_result["companies"].values()
    }

    technology_lookup = sync_result["technology_lookup"]

    participants_by_email = {
        participant.email: participant
        for participant in session.execute(select(Participant)).scalars()
    }

    workbook_paths = sorted(
        OUTPUT_DIR.glob("Learning_Report_Cohort*.xlsx"),
        key=lambda p: OUTPUT_FILENAME_PATTERN.match(p.name).group("month")
    )

    # Sort June -> July -> August specifically (alphabetical
    # sort above is wrong for month names) so the program-phase
    # backfill below applies most-recent-wins in the right order.
    month_order = {"June": 0, "July": 1, "August": 2}
    workbook_paths = sorted(
        workbook_paths,
        key=lambda p: month_order.get(
            OUTPUT_FILENAME_PATTERN.match(p.name).group("month"), 99
        )
    )

    Logger.info(
        f"Step 2/3 - Backfilling attendance from "
        f"{len(workbook_paths)} workbook(s) (already-backfilled cycles "
        f"are skipped)"
    )

    program_phase_by_email = {}

    for workbook_path in workbook_paths:

        _, phases = backfill_workbook(
            session,
            workbook_path,
            companies_by_worksheet,
            technology_lookup,
            participants_by_email
        )

        # Later workbooks overwrite earlier ones - processed in
        # June -> July -> August order, so August (most recent)
        # wins when a value differs.
        program_phase_by_email.update(phases)

    for email, phase_value in program_phase_by_email.items():

        participant = participants_by_email.get(email)

        if participant:
            participant.program_phase = phase_value

    session.commit()

    if program_phase_by_email:
        Logger.success(
            f"Backfilled Program Phase for {len(program_phase_by_email)} "
            f"participant(s)"
        )

    Logger.info("Step 3/3 - Validating totals against source workbooks")

    all_valid = True

    for workbook_path in workbook_paths:

        valid = validate_against_workbook(
            session, workbook_path, companies_by_worksheet
        )

        all_valid = all_valid and valid

    session.close()

    if all_valid:
        Logger.success("Backfill complete - all totals validated clean.")
    else:
        Logger.error(
            "Backfill complete, but some totals did NOT match - see "
            "MISMATCH lines above before trusting this data."
        )


if __name__ == "__main__":
    run()
