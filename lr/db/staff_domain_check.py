"""
=========================================================
Learning Report Automation

Module:
    staff_domain_check.py

Purpose:
    Read-only counts behind switching on Zoom's Foundation-staff rule
    (STAFF_DOMAIN_RULE_FOR_ZOOM in lr/rules/attendance_rules.py): how
    many participants, review-queue rows and saved mappings use an
    @nasscomfoundation.org address. The rule is safe to switch on when
    no participant and no approved match uses the domain - it would
    then only clear queue rows nobody could ever approve.

    Prints counts only, never an address. Runs inside a READ ONLY
    transaction, so it cannot change anything even by mistake.

    Local result on 2026-12-15 (localhost/lr_automation), for
    comparison: participants 0, queue rows 5 (2 addresses; 3 pending,
    7 minutes; 0 approved; 2 rejected), mappings 0.

    --show-participants lists the registered participants who use the
    domain (name, company, active, created date, pending queue rows
    for their address, and whether the address is stored lowercase -
    matching compares lowercased addresses exactly, so a stored
    capital would stop Zoom or Teams matching them, and the staff rule
    would then leave them out) - personal data, so it prints to your terminal
    only; don't paste it anywhere.

Usage:
    python -m lr.db.staff_domain_check --dry-run   # target + SQL, no connection
    python -m lr.db.staff_domain_check             # run the counts
    python -m lr.db.staff_domain_check --show-participants --dry-run
    python -m lr.db.staff_domain_check --show-participants

Version:
    v1.1.0

Author:
    Krishna Sharma
=========================================================
"""

import argparse

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from lr.rules.attendance_rules import STAFF_EMAIL_DOMAIN

DOMAIN_MATCH = "lower(trim({column})) LIKE '%@' || :domain"

QUERIES = {
    "participants on the domain": f"""
        SELECT count(*) FROM participants
        WHERE {DOMAIN_MATCH.format(column="email")}
    """,
    "...of them active": f"""
        SELECT count(*) FROM participants
        WHERE {DOMAIN_MATCH.format(column="email")} AND is_active
    """,
    "review-queue rows from the domain": f"""
        SELECT count(*) FROM unmatched_attendees
        WHERE {DOMAIN_MATCH.format(column="raw_email")}
    """,
    "...distinct addresses": f"""
        SELECT count(DISTINCT lower(trim(raw_email))) FROM unmatched_attendees
        WHERE {DOMAIN_MATCH.format(column="raw_email")}
    """,
    "...pending": f"""
        SELECT count(*) FROM unmatched_attendees
        WHERE {DOMAIN_MATCH.format(column="raw_email")} AND review_status = 'pending'
    """,
    "...pending minutes": f"""
        SELECT coalesce(sum(attendance_minutes), 0) FROM unmatched_attendees
        WHERE {DOMAIN_MATCH.format(column="raw_email")} AND review_status = 'pending'
    """,
    "...approved": f"""
        SELECT count(*) FROM unmatched_attendees
        WHERE {DOMAIN_MATCH.format(column="raw_email")} AND review_status = 'approved'
    """,
    "...rejected": f"""
        SELECT count(*) FROM unmatched_attendees
        WHERE {DOMAIN_MATCH.format(column="raw_email")} AND review_status = 'rejected'
    """,
    "saved mappings from the domain": f"""
        SELECT count(*) FROM reconciliation_mappings
        WHERE {DOMAIN_MATCH.format(column="source_email")}
    """,
}

PARTICIPANTS_SQL = f"""
    SELECT p.name, c.name AS company, p.is_active, p.created_at::date AS created,
           p.email = lower(trim(p.email)) AS email_normalized,
           (SELECT count(*) FROM unmatched_attendees u
            WHERE lower(trim(u.raw_email)) = lower(trim(p.email))
              AND u.review_status = 'pending') AS pending_queue_rows
    FROM participants p
    JOIN companies c ON c.id = p.company_id
    WHERE {DOMAIN_MATCH.format(column="p.email")}
    ORDER BY p.created_at
"""


def main() -> None:

    parser = argparse.ArgumentParser(description=__doc__.split("Usage:")[0])
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Print the target database and the SQL; don't connect.",
    )
    parser.add_argument(
        "--show-participants", action="store_true",
        help="List the participants on the domain instead of the counts "
             "(prints names - keep the output to yourself).",
    )
    args = parser.parse_args()

    from lr.db.session import DATABASE_URL

    target = make_url(DATABASE_URL)
    print(f"staff domain check target: {target.host or '(local file)'}/{target.database}")
    print(f"domain: @{STAFF_EMAIL_DOMAIN}\n")

    queries = (
        {"participants on the domain": PARTICIPANTS_SQL}
        if args.show_participants else QUERIES
    )

    if args.dry_run:
        for label, sql in queries.items():
            print(f"-- {label}\n{' '.join(sql.split())};\n")
        print("Dry run: nothing was read.")
        return

    engine = create_engine(DATABASE_URL)

    try:
        with engine.connect() as connection:
            with connection.begin():
                connection.execute(text("SET TRANSACTION READ ONLY"))
                if args.show_participants:
                    rows = connection.execute(
                        text(PARTICIPANTS_SQL), {"domain": STAFF_EMAIL_DOMAIN}
                    ).all()
                    print(f"{len(rows)} participant(s) on the domain\n")
                    for row in rows:
                        print(
                            f"name: {row.name} | company: {row.company} | "
                            f"active: {row.is_active} | created: {row.created} | "
                            f"pending queue rows: {row.pending_queue_rows} | "
                            f"email stored lowercase: {row.email_normalized}"
                        )
                    return
                for label, sql in QUERIES.items():
                    value = connection.execute(
                        text(sql), {"domain": STAFF_EMAIL_DOMAIN}
                    ).scalar_one()
                    print(f"{label:<36} {value}")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
