"""
=========================================================
Learning Report Automation

Module:
    lr/deep_mentoring/import_roster.py

Purpose:
    Deep Mentoring Phase 2, build step (a): reads the roster
    workbook, links every row to at most one active participant
    (roster_linker.py, same logic Phase 1 uses), and writes the
    result to the database via db_import.py - real groups/
    group_members rows for linked rows, a
    deep_mentoring_review_queue row for anything unlinked.

    Separate entry point from lr.deep_mentoring.cli (Phase 1):
    that one stays read-only end to end. This one is Phase 2's
    write path and needs a write-capable connection
    (readwrite_db.py), not the read-only one Phase 1 enforces at
    the database level.

Usage:
    python -m lr.deep_mentoring.import_roster \\
        --database-url postgresql://... \\
        --imported-by "krishna@nasscomfoundation.org" \\
        [--roster PATH] [--overrides PATH]

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import argparse
import os
import sys
from pathlib import Path

from sqlalchemy.orm import Session

from lr.deep_mentoring.cli import (
    DEFAULT_OVERRIDES,
    DEFAULT_ROSTER,
    load_roster_overrides,
)
from lr.deep_mentoring.db_import import import_roster_links
from lr.deep_mentoring.participants import load_active_participants
from lr.deep_mentoring.readwrite_db import build_readwrite_engine
from lr.deep_mentoring.roster import load_roster
from lr.deep_mentoring.roster_linker import link_roster

DATABASE_URL_ENV = "DEEP_MENTORING_WRITE_DATABASE_URL"


def run_import(
    database_url: str,
    roster_path: Path = DEFAULT_ROSTER,
    overrides_path: Path = DEFAULT_OVERRIDES,
    imported_by: str = "deep_mentoring_roster_import",
) -> dict:
    """Runs one full roster-import pass. Returns db_import.py's
    summary dict plus roster_rows/linked/unlinked counts, mainly
    for tests/reporting."""

    raw_roster_rows = load_roster(roster_path)
    roster_overrides = load_roster_overrides(overrides_path)

    engine = build_readwrite_engine(database_url)

    try:

        active_participants = load_active_participants(engine)
        links = link_roster(raw_roster_rows, active_participants, roster_overrides)

        with Session(engine) as db:
            summary = import_roster_links(db, links, imported_by)

    finally:
        engine.dispose()

    summary["linked"] = sum(1 for link in links if link.method != "unlinked")

    return summary


def main(argv=None) -> int:

    parser = argparse.ArgumentParser(
        description=(
            "Deep Mentoring roster/group import (Phase 2, writes to "
            "the database)."
        )
    )
    parser.add_argument(
        "--database-url",
        default=os.environ.get(DATABASE_URL_ENV),
        help=(
            "Write-capable Postgres connection string. Defaults to "
            f"the {DATABASE_URL_ENV} environment variable so it "
            "never needs to be typed on the command line/shell "
            "history."
        ),
    )
    parser.add_argument(
        "--imported-by", required=True,
        help="Who is running this import (stored as group_members.added_by).",
    )
    parser.add_argument("--roster", type=Path, default=DEFAULT_ROSTER)
    parser.add_argument("--overrides", type=Path, default=DEFAULT_OVERRIDES)

    args = parser.parse_args(argv)

    if not args.database_url:

        print(
            f"No database URL given. Pass --database-url or set "
            f"{DATABASE_URL_ENV}.",
            file=sys.stderr,
        )
        return 2

    summary = run_import(
        args.database_url, args.roster, args.overrides, args.imported_by,
    )

    print(
        f"Roster rows: {summary['roster_rows']}, linked: "
        f"{summary['linked']}, unlinked: {summary['unlinked']}.\n"
        f"Groups: {summary['groups_created']} created, "
        f"{summary['groups_reused']} reused.\n"
        f"Members: {summary['members_created']} created, "
        f"{summary['members_existing']} already existed.\n"
        f"Roster links: {summary['roster_links_created']} created, "
        f"{summary['roster_links_updated']} updated.\n"
        f"Review rows: {summary['review_rows_created']} created, "
        f"{summary['review_rows_existing']} already open, "
        f"{summary['review_rows_resolved']} resolved this run.\n"
        f"Existing links kept (would now fail the surname check, "
        f"never recomputed): {summary['existing_links_kept']}."
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
