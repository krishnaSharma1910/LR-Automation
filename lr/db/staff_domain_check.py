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

    --explain-participants, for each participant on the domain: SPOC
    flag, their queue rows by status / reason / day created / day
    updated / month and technology, and every table that points at the
    record (monthly snapshots, attendance, mappings, groups and
    distribution lists, session recipients, deep mentoring, audit log).
    Counts and labels only, no names or addresses.

Usage:
    python -m lr.db.staff_domain_check --dry-run   # target + SQL, no connection
    python -m lr.db.staff_domain_check             # run the counts
    python -m lr.db.staff_domain_check --show-participants --dry-run
    python -m lr.db.staff_domain_check --show-participants
    python -m lr.db.staff_domain_check --explain-participants --dry-run
    python -m lr.db.staff_domain_check --explain-participants

Version:
    v1.2.0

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

# --explain-participants: for each participant on the domain, what
# their review-queue rows are (and since when), and what else in the
# database points at the record. Counts and labels only - no names,
# no addresses. :pid is the participant's id; :email their address.
PARTICIPANT_IDS_SQL = f"""
    SELECT p.id, p.email, p.is_active, p.is_spoc, c.name AS company
    FROM participants p
    JOIN companies c ON c.id = p.company_id
    WHERE {DOMAIN_MATCH.format(column="p.email")}
    ORDER BY p.created_at
"""

QUEUE_FOR_ADDRESS = "lower(trim(u.raw_email)) = lower(trim(:email))"

EXPLAIN_QUERIES = {
    "queue rows by status / classification / reason / minutes": f"""
        SELECT u.review_status, u.classification, coalesce(u.reason, '-') AS reason,
               (u.attendance_minutes > 0) AS has_minutes, count(*) AS rows
        FROM unmatched_attendees u
        WHERE {QUEUE_FOR_ADDRESS}
        GROUP BY 1, 2, 3, 4 ORDER BY 1, 2, 3, 4
    """,
    "pending rows by day created": f"""
        SELECT u.created_at::date AS created, count(*) AS rows
        FROM unmatched_attendees u
        WHERE {QUEUE_FOR_ADDRESS} AND u.review_status = 'pending'
        GROUP BY 1 ORDER BY 1
    """,
    "pending rows by day last updated": f"""
        SELECT u.updated_at::date AS updated, count(*) AS rows
        FROM unmatched_attendees u
        WHERE {QUEUE_FOR_ADDRESS} AND u.review_status = 'pending'
        GROUP BY 1 ORDER BY 1
    """,
    "pending rows by month / technology / session date": f"""
        SELECT rc.month || ' ' || rc.year AS month, t.name AS technology,
               coalesce(u.session_date::text, 'undated') AS session, count(*) AS rows
        FROM unmatched_attendees u
        JOIN reporting_cycles rc ON rc.id = u.reporting_cycle_id
        JOIN technologies t ON t.id = u.technology_id
        WHERE {QUEUE_FOR_ADDRESS} AND u.review_status = 'pending'
        GROUP BY 1, 2, 3 ORDER BY 1, 2, 3
    """,
    "reporting-cycle snapshots (monthly report rows) it is in": """
        SELECT rc.month || ' ' || rc.year AS month, count(*) AS rows
        FROM reporting_cycle_participants r
        JOIN reporting_cycles rc ON rc.id = r.reporting_cycle_id
        WHERE r.participant_id = :pid
        GROUP BY 1 ORDER BY 1
    """,
    "attendance records": """
        SELECT count(*) AS rows,
               count(*) FILTER (WHERE a.raw_minutes > 0) AS with_minutes
        FROM attendance_records a WHERE a.participant_id = :pid
    """,
    "attendance corrections": """
        SELECT count(*) AS rows FROM attendance_corrections WHERE participant_id = :pid
    """,
    "saved mappings onto it": """
        SELECT active, count(*) AS rows FROM reconciliation_mappings
        WHERE registered_participant_id = :pid GROUP BY 1
    """,
    "queue rows suggesting or resolved to it": """
        SELECT count(*) FILTER (WHERE suggested_participant_id = :pid) AS suggested,
               count(*) FILTER (WHERE resolved_participant_id = :pid) AS resolved
        FROM unmatched_attendees
    """,
    "groups it is a member of (and their distribution lists)": """
        SELECT g.name AS group_name, g.type, g.active AS group_active,
               coalesce(string_agg(dl.name, ', '), '-') AS distribution_lists
        FROM group_members gm
        JOIN groups g ON g.id = gm.group_id
        LEFT JOIN distribution_list_groups dlg ON dlg.group_id = g.id
        LEFT JOIN distribution_lists dl ON dl.id = dlg.distribution_list_id
        WHERE gm.participant_id = :pid
        GROUP BY g.id, g.name, g.type, g.active ORDER BY g.name
    """,
    "session invitations / deliveries logged": """
        SELECT count(*) AS rows FROM session_recipients WHERE participant_id = :pid
    """,
    "deep-mentoring attendance rows": """
        SELECT count(*) AS rows FROM deep_mentoring_attendance WHERE participant_id = :pid
    """,
    "audit-log entries": """
        SELECT count(*) AS rows FROM participant_audit_log WHERE participant_id = :pid
    """,
}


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
    parser.add_argument(
        "--explain-participants", action="store_true",
        help="For each participant on the domain: their queue rows by "
             "status, reason, day and month, and every table that points "
             "at the record. Counts and labels only.",
    )
    args = parser.parse_args()

    from lr.db.session import DATABASE_URL

    target = make_url(DATABASE_URL)
    print(f"staff domain check target: {target.host or '(local file)'}/{target.database}")
    print(f"domain: @{STAFF_EMAIL_DOMAIN}\n")

    if args.explain_participants:
        explain_participants(DATABASE_URL, args.dry_run)
        return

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


def explain_participants(database_url: str, dry_run: bool) -> None:

    if dry_run:
        for label, sql in {"participants": PARTICIPANT_IDS_SQL, **EXPLAIN_QUERIES}.items():
            print(f"-- {label}\n{' '.join(sql.split())};\n")
        print("Dry run: nothing was read.")
        return

    engine = create_engine(database_url)

    try:
        with engine.connect() as connection:
            with connection.begin():
                connection.execute(text("SET TRANSACTION READ ONLY"))
                participants = connection.execute(
                    text(PARTICIPANT_IDS_SQL), {"domain": STAFF_EMAIL_DOMAIN}
                ).all()
                print(f"{len(participants)} participant(s) on the domain")
                for number, p in enumerate(participants, start=1):
                    print(
                        f"\n=== participant {number} | company: {p.company} | "
                        f"active: {p.is_active} | SPOC: {p.is_spoc}"
                    )
                    for label, sql in EXPLAIN_QUERIES.items():
                        result = connection.execute(
                            text(sql), {"pid": p.id, "email": p.email}
                        )
                        rows = result.all()
                        print(f"\n-- {label}")
                        if not rows:
                            print("   (none)")
                        for row in rows:
                            print("   " + " | ".join(
                                f"{key}: {value}"
                                for key, value in zip(result.keys(), row)
                            ))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
