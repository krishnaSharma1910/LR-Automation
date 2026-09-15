"""
=========================================================
Learning Report Automation

Module:
    dataverse_reconciliation.py

Purpose:
    Read-only diff between a Dataverse participant extract and
    live Postgres, keyed on lowercased email (contract clause 3:
    Postgres is the system of record being checked, not a source
    being imported into).

    Finding 1 (2026-09-15 unblock packet): every row Stream B has
    extracted from Dataverse so far is test data - all five groups
    are Custom List, none are Company, and no real participant
    exists there at all. So this run is a one-shot verification
    that Dataverse holds nothing production depends on, not a
    review workflow. The per-difference reviewer screen and the
    decisions-file apply path from the original spec are
    deliberately NOT built here - there is nothing real yet to
    decide. Build those when a real (non-test) difference shows up.

    Nothing in this module writes. It only reads Postgres and the
    extract file, and produces a report.

    is_test_data on the extract is DERIVED by Stream B from group
    membership (the five SCALE TEST groups), not read off an actual
    Dataverse column (Finding 2) - treated as informational, not
    authoritative. A future extract without it should not assume a
    marker column exists.

Usage:
    python -m lr.db.dataverse_reconciliation diff \\
        --extract <dataverse_participant_extract.csv> \\
        --out <report.json>

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select

from lr.core.logger import Logger
from lr.core.option_sets import GROUP_TYPES
from lr.db.models import Company, Participant
from lr.db.session import get_session

COMPANY_GROUP_TYPE = 100000000

# Category precedence when a row could plausibly fall into more than
# one - test data is checked first, ahead of any real-looking match,
# so a coincidental collision with a real address is never treated as
# reconciliation evidence.
TEST_DATA = "TEST_DATA"
MATCH = "MATCH"
FIELD_DIFF = "FIELD_DIFF"
DATAVERSE_ONLY = "DATAVERSE_ONLY"
INACTIVE_IN_POSTGRES = "INACTIVE_IN_POSTGRES"
POSTGRES_ONLY = "POSTGRES_ONLY"
DUPLICATE_IN_DATAVERSE = "DUPLICATE_IN_DATAVERSE"


def _truthy(value: str) -> bool:
    return str(value).strip().upper() in {"TRUE", "1", "YES"}


def load_extract(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))

    required = {
        "record_id", "email", "name", "modifiedon", "group_guid",
        "group_name", "group_type_int", "is_test_data", "extract_timestamp_utc",
    }
    missing = required - set(rows[0]) if rows else required
    if missing:
        raise ValueError(f"extract is missing column(s): {sorted(missing)}")

    for row in rows:
        row["email"] = row["email"].strip().lower()
        row["group_type_int"] = int(row["group_type_int"])
        row["is_test_data"] = _truthy(row["is_test_data"])

    return rows


def _group_type_note(group_type_int: int) -> str | None:
    """None for a Company-type group (handled by company matching
    below); otherwise the reason this row's group can't set
    company_id - see contract D1, E4 withdrawn."""

    if group_type_int == COMPANY_GROUP_TYPE:
        return None

    label = GROUP_TYPES.get(group_type_int, f"unknown type {group_type_int}")
    return f"NON_COMPANY_GROUP: {label} group - never sets company_id (D1)"


def diff(extract_rows: list[dict], db) -> dict:

    participants = db.execute(select(Participant)).scalars().all()
    active_by_email = {p.email: p for p in participants if p.is_active}
    inactive_by_email = {p.email: p for p in participants if not p.is_active}

    companies_by_name = {c.name: c for c in db.execute(select(Company)).scalars().all()}

    email_counts = Counter(row["email"] for row in extract_rows)
    seen_emails = set()

    items = []

    for row in extract_rows:

        email = row["email"]
        notes = []

        if row["is_test_data"]:
            category = TEST_DATA
        elif email_counts[email] > 1 and email not in seen_emails:
            category = DUPLICATE_IN_DATAVERSE
        elif email in active_by_email:
            participant = active_by_email[email]
            diffs = {}
            if participant.name.strip().lower() != row["name"].strip().lower():
                diffs["name"] = {"postgres": participant.name, "dataverse": row["name"]}
            category = FIELD_DIFF if diffs else MATCH
            if diffs:
                notes.append(f"differs on: {sorted(diffs)}")
        elif email in inactive_by_email:
            category = INACTIVE_IN_POSTGRES
            notes.append("deactivated in Postgres - default action is keep inactive (clause 0/21)")
        else:
            category = DATAVERSE_ONLY

        seen_emails.add(email)

        group_note = _group_type_note(row["group_type_int"])
        if group_note:
            notes.append(group_note)
        elif row["group_type_int"] == COMPANY_GROUP_TYPE and row["group_name"] not in companies_by_name:
            notes.append(f"UNMAPPED_COMPANY: no Postgres company named {row['group_name']!r}")

        items.append({
            "category": category,
            "email": email,
            "dataverse": {
                "record_id": row["record_id"],
                "name": row["name"],
                "modifiedon": row["modifiedon"],
                "group_guid": row["group_guid"],
                "group_name": row["group_name"],
                "group_type_int": row["group_type_int"],
                "group_type_label": GROUP_TYPES.get(row["group_type_int"]),
                "is_test_data": row["is_test_data"],
            },
            "postgres": (
                {"id": active_by_email[email].id, "name": active_by_email[email].name}
                if email in active_by_email
                else {"id": inactive_by_email[email].id, "name": inactive_by_email[email].name}
                if email in inactive_by_email
                else None
            ),
            "notes": notes,
        })

    extract_emails = set(email_counts)
    postgres_only = [
        {"category": POSTGRES_ONLY, "email": email, "dataverse": None,
         "postgres": {"id": p.id, "name": p.name}, "notes": []}
        for email, p in sorted(active_by_email.items())
        if email not in extract_emails
    ]

    all_items = items + postgres_only
    counts = Counter(item["category"] for item in all_items)

    return {
        "items": all_items,
        "counts": dict(sorted(counts.items())),
        "extract_row_count": len(extract_rows),
        "postgres_active_count": len(active_by_email),
        "postgres_inactive_count": len(inactive_by_email),
    }


def run_diff(extract_path: Path, out_path: Path) -> dict:

    rows = load_extract(extract_path)
    db = get_session()

    try:
        result = diff(rows, db)
    finally:
        db.close()

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "extract_file": extract_path.name,
        **result,
    }
    payload["items_sha256"] = hashlib.sha256(
        json.dumps(payload["items"], sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()

    out_path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")

    return payload


def main():

    parser = argparse.ArgumentParser(description="Read-only Dataverse/Postgres participant diff")
    subparsers = parser.add_subparsers(dest="command", required=True)

    diff_parser = subparsers.add_parser("diff", help="Run the diff and write a report")
    diff_parser.add_argument("--extract", required=True, type=Path)
    diff_parser.add_argument("--out", required=True, type=Path)

    args = parser.parse_args()

    if args.command == "diff":
        payload = run_diff(args.extract, args.out)

        Logger.success(f"Wrote {args.out}")
        Logger.info(f"Extract rows: {payload['extract_row_count']}")
        Logger.info(f"Postgres active: {payload['postgres_active_count']}, inactive: {payload['postgres_inactive_count']}")
        for category, count in payload["counts"].items():
            Logger.info(f"  {category}: {count}")


if __name__ == "__main__":
    main()
