"""
=========================================================
Learning Report Automation

Module:
    participant_admin.py

Purpose:
    Small, auditable command-line tool for making one-off
    corrections directly against the database - the stopgap
    for participant CRUD until a proper frontend exists.

    Every change goes through here rather than a raw DB edit
    so it's logged in participant_audit_log (who changed what,
    from what, to what, and why) instead of silently
    overwriting a field with no trace - the same concern that
    motivated that table in the first place.

    Looks participants up by their CURRENT email rather than
    by name - name collisions are possible across a ~700-person
    roster, email is the schema's actual unique identifier.

Usage:
    python -m lr.db.participant_admin update-email \\
        --current-email najma.vali@dell.com \\
        --new-email najmastar8@gmail.com \\
        [--changed-by "someone@example.com"] \\
        [--reason "now joins sessions from personal email"]

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import argparse

from sqlalchemy import select

from lr.core.logger import Logger
from lr.db.session import get_session
from lr.db.models import Participant, ParticipantAuditLog


def update_email(
    session,
    current_email: str,
    new_email: str,
    changed_by: str,
    reason: str | None = None
) -> bool:

    current_email = current_email.strip().lower()
    new_email = new_email.strip().lower()

    participant = session.execute(
        select(Participant).where(Participant.email == current_email)
    ).scalar_one_or_none()

    if participant is None:
        Logger.error(f"No participant found with email: {current_email}")
        return False

    if participant.email == new_email:
        Logger.warning(
            f"{participant.name} already has email {new_email} - no change"
        )
        return False

    existing = session.execute(
        select(Participant).where(Participant.email == new_email)
    ).scalar_one_or_none()

    if existing is not None:
        Logger.error(
            f"Cannot update {participant.name}: {new_email} is already "
            f"registered to {existing.name}"
        )
        return False

    old_email = participant.email
    participant.email = new_email

    session.add(
        ParticipantAuditLog(
            participant_id=participant.id,
            changed_by=changed_by,
            field="email",
            old_value=old_email,
            new_value=new_email,
            source=reason or "manual_correction"
        )
    )

    session.commit()

    Logger.success(
        f"{participant.name}: {old_email} -> {new_email}"
    )

    return True


def main():

    parser = argparse.ArgumentParser(
        description="Participant admin (stopgap until a CRUD frontend exists)"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    update_email_parser = subparsers.add_parser(
        "update-email", help="Change a participant's registered email"
    )
    update_email_parser.add_argument("--current-email", required=True)
    update_email_parser.add_argument("--new-email", required=True)
    update_email_parser.add_argument(
        "--changed-by", default="manual_cli"
    )
    update_email_parser.add_argument("--reason", default=None)

    args = parser.parse_args()

    session = get_session()

    if args.command == "update-email":
        update_email(
            session,
            args.current_email,
            args.new_email,
            args.changed_by,
            args.reason
        )

    session.close()


if __name__ == "__main__":
    main()
