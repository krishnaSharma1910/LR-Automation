"""
=========================================================
Learning Report Automation

Module:
    staff_queue_close.py

Purpose:
    One-off clean-up for switching on the Foundation-staff rule
    (STAFF_DOMAIN_RULE_FOR_ZOOM in lr/rules/attendance_rules.py):
    closes pending review-queue rows from @nasscomfoundation.org
    addresses as rejected, the same way a re-run closes them
    (write_path.close_left_out_attendees): reason "Foundation staff",
    reviewed_by "auto: left out". Rows are updated, never deleted.

    Skipped, so they stay pending for a person to decide:
    - an address that belongs to any registered participant (active
      or not) - registered participants are never left out;
    - an address with an active saved mapping to a participant.
    Rows someone already approved or rejected are not touched.

    Prints counts only, never an address.

Usage:
    python -m lr.db.staff_queue_close --dry-run   # target + SQL, no connection
    python -m lr.db.staff_queue_close             # preview: read-only counts
    python -m lr.db.staff_queue_close --apply     # close the rows

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import argparse

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from lr.rules.attendance_rules import STAFF_EMAIL_DOMAIN, STAFF_REASON

REVIEWED_BY = "auto: left out"

ON_DOMAIN = "lower(trim(u.raw_email)) LIKE '%@' || :domain"

IS_PARTICIPANT = """EXISTS (
    SELECT 1 FROM participants p
    WHERE lower(trim(p.email)) = lower(trim(u.raw_email)))"""

IS_MAPPED = """EXISTS (
    SELECT 1 FROM reconciliation_mappings m
    WHERE m.active AND lower(trim(m.source_email)) = lower(trim(u.raw_email)))"""

PENDING_ON_DOMAIN = f"u.review_status = 'pending' AND {ON_DOMAIN}"

TO_CLOSE = f"{PENDING_ON_DOMAIN} AND NOT {IS_PARTICIPANT} AND NOT {IS_MAPPED}"

PREVIEW = {
    "pending rows on the domain": f"""
        SELECT count(*) FROM unmatched_attendees u WHERE {PENDING_ON_DOMAIN}
    """,
    "...skipped: a participant's address": f"""
        SELECT count(*) FROM unmatched_attendees u
        WHERE {PENDING_ON_DOMAIN} AND {IS_PARTICIPANT}
    """,
    "...skipped: a mapped address": f"""
        SELECT count(*) FROM unmatched_attendees u
        WHERE {PENDING_ON_DOMAIN} AND NOT {IS_PARTICIPANT} AND {IS_MAPPED}
    """,
    "...to close": f"""
        SELECT count(*) FROM unmatched_attendees u WHERE {TO_CLOSE}
    """,
}

CLOSE = f"""
    UPDATE unmatched_attendees
    SET review_status = 'rejected',
        reviewed_by = :reviewed_by,
        reason = :reason,
        resolved_at = CURRENT_TIMESTAMP,
        updated_at = CURRENT_TIMESTAMP
    WHERE id IN (SELECT u.id FROM unmatched_attendees u WHERE {TO_CLOSE})
"""


def _one_line(sql: str) -> str:
    return " ".join(sql.split())


PARAMS = {
    "domain": STAFF_EMAIL_DOMAIN,
    "reason": STAFF_REASON,
    "reviewed_by": REVIEWED_BY,
}


def close_staff_rows(connection, apply: bool) -> dict:
    """Counts the rows (PREVIEW labels) and, with apply, closes them
    in the caller's transaction. "closed" is 0 without apply. Raises,
    so the caller's transaction rolls back, if the update touches a
    different number of rows than were counted."""

    counts = {
        label: connection.execute(text(sql), PARAMS).scalar_one()
        for label, sql in PREVIEW.items()
    }
    counts["closed"] = 0

    if apply:
        counts["closed"] = connection.execute(text(CLOSE), PARAMS).rowcount

        if counts["closed"] != counts["...to close"]:
            raise RuntimeError(
                f"Closed {counts['closed']} row(s) but the preview counted "
                f"{counts['...to close']}; rolled back, nothing changed."
            )

    return counts


def main() -> None:

    parser = argparse.ArgumentParser(description=__doc__.split("Usage:")[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run", action="store_true",
        help="Print the target database and the SQL; don't connect.",
    )
    mode.add_argument(
        "--apply", action="store_true",
        help="Close the rows (one transaction). Without it, only counts.",
    )
    args = parser.parse_args()

    from lr.db.session import DATABASE_URL

    target = make_url(DATABASE_URL)
    print(f"staff queue close target: {target.host or '(local file)'}/{target.database}")
    print(f"domain: @{STAFF_EMAIL_DOMAIN}\n")

    if args.dry_run:
        for label, sql in PREVIEW.items():
            print(f"-- {label}\n{_one_line(sql)};\n")
        print(f"-- --apply runs\n{_one_line(CLOSE)};\n")
        print(f"-- with reason = '{STAFF_REASON}', reviewed_by = '{REVIEWED_BY}'")
        print("Dry run: nothing was read or changed.")
        return

    engine = create_engine(DATABASE_URL)

    try:
        with engine.connect() as connection:
            with connection.begin():
                if not args.apply:
                    connection.execute(text("SET TRANSACTION READ ONLY"))
                counts = close_staff_rows(connection, apply=args.apply)
        for label in PREVIEW:
            print(f"{label:<40} {counts[label]}")
        if args.apply:
            print(f"\nClosed {counts['closed']} row(s) as rejected ({STAFF_REASON}, {REVIEWED_BY}).")
        else:
            print("\nPreview only: nothing was changed. Add --apply to close the rows.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
