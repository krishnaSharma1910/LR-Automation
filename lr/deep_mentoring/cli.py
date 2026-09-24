"""
=========================================================
Learning Report Automation

Module:
    lr/deep_mentoring/cli.py

Purpose:
    Orchestrates one Deep Mentoring attendance run: reads the
    roster workbook, links every roster row to at most one
    active participant (roster_linker.py - read-only against
    Postgres, before any Zoom matching), reads a sessions.csv
    manifest (which Zoom file goes with which group and session
    number - the admin's choice, D1/D3), an optional
    resolutions.csv (Krishna's confirmed Zoom-attendee Review
    answers) and an optional roster_overrides.csv (Krishna's
    roster-email -> participant-email overrides, which always
    win over automatic linking), and writes the attendance
    workbook. No database writes anywhere in this module - see
    readonly_db.py for how that's enforced, not just intended.

Usage:
    python -m lr.deep_mentoring \\
        --database-url postgresql://... \\
        [--roster PATH] [--sessions PATH]
        [--resolutions PATH] [--overrides PATH]
        [--output PATH]

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import argparse
import csv
import os
import sys
from pathlib import Path

from config.settings import DATA_DIR
from lr.deep_mentoring.matcher import match_zoom_file
from lr.deep_mentoring.participants import load_active_participants
from lr.deep_mentoring.readonly_db import build_readonly_engine
from lr.deep_mentoring.roster import load_roster, normalize_email, normalize_group_code
from lr.deep_mentoring.roster_linker import link_roster
from lr.deep_mentoring.workbook import build_workbook
from lr.deep_mentoring.zoom_export_parser import DeepMentoringZoomParser

DEEP_MENTORING_DIR = DATA_DIR / "deep_mentoring"

DEFAULT_ROSTER = (
    DEEP_MENTORING_DIR
    / "Phase 1+2,2 Deep mentoring Participant Database (1).xlsx"
)
DEFAULT_SESSIONS = DEEP_MENTORING_DIR / "sessions.csv"
DEFAULT_RESOLUTIONS = DEEP_MENTORING_DIR / "resolutions.csv"
DEFAULT_OVERRIDES = DEEP_MENTORING_DIR / "roster_overrides.csv"
DEFAULT_OUTPUT = (
    DEEP_MENTORING_DIR / "output" / "Deep_Mentoring_Attendance.xlsx"
)

DATABASE_URL_ENV = "DEEP_MENTORING_DATABASE_URL"


def load_sessions_manifest(path: Path) -> list:
    """Each row: {"file", "group", "session"} - file is the real
    on-disk name (with spaces), group is the exact roster group
    code, session is the admin-chosen session number (D3)."""

    with open(path, newline="", encoding="utf-8-sig") as handle:

        rows = list(csv.DictReader(handle))

    manifest = []

    for row in rows:

        manifest.append({
            "file": row["file"].strip(),
            "group": normalize_group_code(row["group"]),
            "session": int(row["session"]),
        })

    return manifest


def load_resolutions(path: Path) -> dict:
    """{(group, session, raw_name, raw_email): "reject" | assign_email}

    Every row must name who made the call (resolved_by) - a
    resolution with no attributed reviewer is exactly the problem
    this column exists to prevent (see DEEP_MENTORING.md)."""

    if not path.exists():
        return {}

    resolutions = {}

    with open(path, newline="", encoding="utf-8-sig") as handle:

        for row in csv.DictReader(handle):

            resolved_by = row["resolved_by"].strip()

            if not resolved_by:

                raise ValueError(
                    f"{path}: row for '{row['raw_name']}' has no "
                    "resolved_by - every resolution must name who "
                    "made the call."
                )

            key = (
                normalize_group_code(row["group"]),
                int(row["session"]),
                row["raw_name"].strip(),
                normalize_email(row["raw_email"]),
            )

            value = row["resolution"].strip()

            resolutions[key] = (
                "reject" if value.lower() == "reject" else value
            )

    return resolutions


def load_roster_overrides(path: Path) -> dict:
    """{roster_email: participant_email} - Krishna's hand-filled
    fixes for roster rows Phase 0 couldn't match to a
    participant by email alone."""

    if not path.exists():
        return {}

    overrides = {}

    with open(path, newline="", encoding="utf-8-sig") as handle:

        for row in csv.DictReader(handle):

            roster_email = normalize_email(row["roster_email"])
            participant_email = normalize_email(row["participant_email"])

            if roster_email and participant_email:
                overrides[roster_email] = participant_email

    return overrides


def _reference_diff_warnings(roster_rows: list, attendance: dict, group: str) -> list:
    """
    The AI sheet's hand-filled "DM Session 1" column predates
    this pipeline. When we're computing group AI's session 1,
    cross-check against it and surface any difference as a
    Warnings row - never as data (see roster.py's docstring on
    reference_session_1). A difference is expected whenever this
    pipeline finds someone the hand-filled column missed (D2:
    presence doesn't require a minimum duration); the point is
    making every such difference visible, not silencing them.

    Only runs the per-member comparison when at least one member
    of this group has an actual hand-tally entry
    (reference_session_1_filled) - some groups' rows are entirely
    blank in that column (no hand-tally was ever done for their
    real session 1), and comparing against an empty column would
    manufacture a "difference" for every single present member
    rather than reporting a real one. A group with nothing to
    compare against gets one explanatory warning instead.
    """

    group_rows = [row for row in roster_rows if row["group"] == group]

    if not any(row["reference_session_1_filled"] for row in group_rows):

        return [{
            "type": "no_reference",
            "group": group,
            "detail": "No hand-tally reference for this group/session.",
        }]

    warnings = []

    present_emails = attendance.get((group, 1), {})

    for roster_row in group_rows:

        if roster_row["reference_session_1"] is None:
            continue

        computed_present = roster_row["email"] in present_emails

        if computed_present != roster_row["reference_session_1"]:

            warnings.append({
                "type": "reference_difference",
                "group": group,
                "detail": (
                    f"Session 1: hand-filled 'DM Session 1' marks "
                    f"'{roster_row['name']}' as "
                    f"{'present' if roster_row['reference_session_1'] else 'not present'}, "
                    f"computed attendance says "
                    f"{'present' if computed_present else 'absent'}."
                ),
            })

    return warnings


def enrich_roster_row(link) -> dict:
    """
    Merges a RosterLink back onto its roster row: linked_email/
    linked_name (used by matcher.py's identity-widened matching),
    linked_company_name/linked_worksheet_name (used by
    workbook.py), linked_participant_id (used by Phase 2's
    attendance_import.py to write deep_mentoring_attendance rows),
    and link_method/link_score (for the Roster Links sheet). A
    roster row with no link keeps None/"unlinked" for all of these
    - matcher.py's identity indexing already treats a missing
    linked_email/linked_name as "no widening, roster identity
    only".
    """

    enriched = dict(link.roster_row)

    participant = link.participant

    enriched["linked_participant_id"] = participant["id"] if participant else None
    enriched["linked_email"] = participant["email"] if participant else None
    enriched["linked_name"] = participant["name"] if participant else None
    enriched["linked_company_name"] = (
        participant["company_name"] if participant else None
    )
    enriched["linked_worksheet_name"] = (
        participant["worksheet_name"] if participant else None
    )
    enriched["link_method"] = link.method
    enriched["link_score"] = link.score
    enriched["link_note"] = link.note

    return enriched


def run(
    database_url: str,
    roster_path: Path = DEFAULT_ROSTER,
    sessions_path: Path = DEFAULT_SESSIONS,
    resolutions_path: Path = DEFAULT_RESOLUTIONS,
    overrides_path: Path = DEFAULT_OVERRIDES,
    output_path: Path = DEFAULT_OUTPUT,
) -> dict:
    """Runs one full attendance pass and writes the workbook.
    Returns a small summary dict, mainly for tests/reporting -
    the workbook itself is the real output."""

    raw_roster_rows = load_roster(roster_path)

    manifest = load_sessions_manifest(sessions_path)
    resolutions = load_resolutions(resolutions_path)
    roster_overrides = load_roster_overrides(overrides_path)

    engine = build_readonly_engine(database_url)

    try:
        active_participants = load_active_participants(engine)
    finally:
        engine.dispose()

    links = link_roster(raw_roster_rows, active_participants, roster_overrides)

    roster_rows = [enrich_roster_row(link) for link in links]

    roster_by_group: dict = {}

    for row in roster_rows:
        roster_by_group.setdefault(row["group"], []).append(row)

    all_review_rows: list = []
    all_warning_rows: list = []

    # --- roster-link questions, before any Zoom file is touched ---

    for link in links:

        if link.review:

            all_review_rows.append({
                "kind": "roster_link",
                "group": link.roster_row["group"],
                "session": None,
                "raw_name": link.roster_row["name"],
                "raw_email": link.roster_row["email"],
                "minutes": None,
                "candidates": link.candidates,
                "reason": link.review_reason,
            })

        if link.method == "unlinked":

            all_warning_rows.append({
                "type": "no_participant_match",
                "group": link.roster_row["group"],
                "detail": (
                    f"'{link.roster_row['name']}' "
                    f"({link.roster_row['email']}) has no linked "
                    f"participant record - {link.review_reason}"
                ),
            })

    # --- Zoom attendance, one manifest row at a time ---

    attendance: dict = {}
    processed_sessions_by_group: dict = {}
    session_numbers: set = set()

    for manifest_row in manifest:

        group = manifest_row["group"]
        session_number = manifest_row["session"]

        file_path = DEEP_MENTORING_DIR / manifest_row["file"]

        zoom_df = DeepMentoringZoomParser.load(file_path)

        group_members = roster_by_group.get(group, [])

        outcome = match_zoom_file(
            zoom_df, group, session_number, group_members,
            roster_rows, resolutions, manifest_row["file"],
        )

        attendance[(group, session_number)] = outcome.present_minutes
        processed_sessions_by_group.setdefault(group, set()).add(session_number)
        session_numbers.add(session_number)

        for review_row in outcome.review_rows:

            review_row["kind"] = "zoom_attendee"
            review_row["reason"] = review_row.pop("resolution_error", "")

        all_review_rows.extend(outcome.review_rows)
        all_warning_rows.extend(outcome.warnings)

        if group.startswith("DM-AI-") and session_number == 1:

            all_warning_rows.extend(
                _reference_diff_warnings(roster_rows, attendance, group)
            )

    build_workbook(
        roster_rows, sorted(session_numbers), attendance,
        processed_sessions_by_group, all_review_rows, all_warning_rows,
        output_path,
    )

    return {
        "roster_rows": len(roster_rows),
        "linked": sum(1 for link in links if link.method != "unlinked"),
        "linked_by_method": {
            method: sum(1 for link in links if link.method == method)
            for method in (
                "exact_email", "name_plus_username",
                "name_plus_company", "manual_override",
            )
        },
        "unlinked": sum(1 for link in links if link.method == "unlinked"),
        "files_processed": len(manifest),
        "review_rows": len(all_review_rows),
        "warning_rows": len(all_warning_rows),
        "output_path": str(output_path),
    }


def main(argv=None) -> int:

    parser = argparse.ArgumentParser(
        description="Deep Mentoring attendance tally (Phase 1, read-only)."
    )
    parser.add_argument(
        "--database-url",
        default=os.environ.get(DATABASE_URL_ENV),
        help=(
            "Production Postgres connection string, read-only "
            f"(branch production, database neondb). Defaults to "
            f"the {DATABASE_URL_ENV} environment variable so it "
            "never needs to be typed on the command line/shell "
            "history."
        ),
    )
    parser.add_argument("--roster", type=Path, default=DEFAULT_ROSTER)
    parser.add_argument("--sessions", type=Path, default=DEFAULT_SESSIONS)
    parser.add_argument("--resolutions", type=Path, default=DEFAULT_RESOLUTIONS)
    parser.add_argument("--overrides", type=Path, default=DEFAULT_OVERRIDES)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)

    args = parser.parse_args(argv)

    if not args.database_url:

        print(
            f"No database URL given. Pass --database-url or set "
            f"{DATABASE_URL_ENV}.",
            file=sys.stderr,
        )
        return 2

    summary = run(
        args.database_url, args.roster, args.sessions,
        args.resolutions, args.overrides, args.output,
    )

    print(
        f"Linked {summary['linked']}/{summary['roster_rows']} roster rows "
        f"({summary['linked_by_method']}), {summary['unlinked']} unlinked.\n"
        f"Processed {summary['files_processed']} file(s), "
        f"{summary['review_rows']} review row(s), "
        f"{summary['warning_rows']} warning(s).\n"
        f"Wrote {summary['output_path']}"
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
