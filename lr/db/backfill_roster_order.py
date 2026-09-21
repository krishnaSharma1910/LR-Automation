"""
=========================================================
Learning Report Automation

Module:
    backfill_roster_order.py

Purpose:
    One-time population of Participant.roster_order from
    Learning_Report_Cohort6_Phase2_August2026.xlsx - the last
    report generated the old, pre-roster-snapshot way, straight
    off a hand-arranged template, so its per-company row order
    is the one everyone's used to reading. September 2026 was
    the first cycle to go through the new snapshot pipeline,
    which has no ORDER BY anywhere in the chain that builds a
    company's roster rows (lr/db/roster_snapshot.py) and so
    produced a different, DB-incidental order with no code
    change - this backfill establishes the baseline that
    ordering now sorts by, going forward, for every cycle.

    Only sets roster_order for participants actually present in
    the August workbook. Anyone not on that roster (added since)
    is left NULL and sorts after everyone who has a value - see
    the ORDER BY in lr/db/roster_snapshot.py.

    Safe to re-run: always re-derives from the same source
    workbook and overwrites, rather than skipping if already
    set.

Usage:
    python -m lr.db.backfill_roster_order

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from pathlib import Path

from sqlalchemy import select

from openpyxl import load_workbook

from config.settings import OUTPUT_DIR

from lr.core.logger import Logger
from lr.reports.company_report import CompanyReport
from lr.db.session import get_session
from lr.db.models import Company, Participant

SOURCE_WORKBOOK = OUTPUT_DIR / "Learning_Report_Cohort6_Phase2_August2026.xlsx"


def backfill_from_workbook(session, workbook_path: Path) -> int:

    if not workbook_path.exists():
        raise FileNotFoundError(
            f"{workbook_path} not found - this backfill reads the actual "
            f"August output workbook as the source of the legacy row order."
        )

    companies_by_worksheet = {
        company.worksheet_name: company
        for company in session.execute(select(Company)).scalars()
    }

    participants_by_email = {
        participant.email: participant
        for participant in session.execute(select(Participant)).scalars()
    }

    workbook = load_workbook(workbook_path, data_only=False)

    updated = 0
    unresolved_emails = set()

    for sheet_name in workbook.sheetnames:

        if sheet_name not in companies_by_worksheet:
            continue

        worksheet = workbook[sheet_name]

        if not CompanyReport.is_valid_company_sheet(worksheet):
            continue

        column_map = CompanyReport.get_column_mapping(worksheet)

        # dict preserves insertion order, and get_participant_rows()
        # scans top-to-bottom, so this IS the worksheet's row order.
        participant_rows = CompanyReport.get_participant_rows(
            worksheet, column_map
        )

        for position, email in enumerate(participant_rows):

            participant = participants_by_email.get(email)

            if participant is None:
                unresolved_emails.add(email)
                continue

            participant.roster_order = position
            updated += 1

    session.commit()

    Logger.success(
        f"{workbook_path.name}: set roster_order for {updated} participant(s)"
    )

    if unresolved_emails:
        Logger.warning(
            f"{workbook_path.name}: {len(unresolved_emails)} email(s) in "
            f"the workbook aren't in the current roster - skipped "
            f"(roster has likely changed since this workbook was "
            f"generated)"
        )

    return updated


def run():

    session = get_session()

    try:
        backfill_from_workbook(session, SOURCE_WORKBOOK)
    finally:
        session.close()


if __name__ == "__main__":
    run()
