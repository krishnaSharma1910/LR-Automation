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
from lr.db.models import Participant, ParticipantAuditLog, Company

# Fields update_participant() is allowed to change - deliberately
# excludes is_active (use set_active(), which has its own
# no-op/reactivation handling) and created_at/updated_at
# (managed by the ORM, not user-editable).
EDITABLE_FIELDS = {"name", "email", "company_id", "is_spoc", "program_phase"}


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


def create_participant(
    session,
    name: str,
    email: str,
    company_id: int,
    is_spoc: bool = False,
    program_phase: str | None = None,
    changed_by: str = "api",
    source: str = "api",
):
    """
    Returns (participant, error) - error is None on success,
    otherwise a human-readable reason and participant is None.
    Same tuple convention as update_participant()/set_active()
    below, so callers (e.g. the API service layer) can translate
    it to the right HTTP status without parsing exception types.

    source is recorded on the audit row, so a bulk caller (the
    Dataverse reconciliation, a staging seed) is distinguishable
    from an ordinary API create rather than all reading "api".
    """

    email = email.strip().lower()

    existing = session.execute(
        select(Participant).where(Participant.email == email)
    ).scalar_one_or_none()

    if existing is not None:
        return None, f"{email} is already registered (participant {existing.id})"

    company = session.get(Company, company_id)

    if company is None:
        return None, f"No company with id {company_id}"

    participant = Participant(
        name=name,
        email=email,
        company_id=company_id,
        is_spoc=is_spoc,
        program_phase=program_phase,
        is_active=True,
    )

    session.add(participant)
    session.flush()

    session.add(
        ParticipantAuditLog(
            participant_id=participant.id,
            changed_by=changed_by,
            field="created",
            old_value=None,
            new_value=email,
            source=source,
        )
    )

    session.commit()
    session.refresh(participant)

    return participant, None


def update_participant(
    session,
    participant_id: int,
    changes: dict,
    changed_by: str,
    source: str = "manual_correction",
):
    """
    Generic field-by-field update with one audit log entry per
    field that actually changed. changes may include any of
    EDITABLE_FIELDS; anything else is rejected rather than
    silently ignored, so a typo'd field name surfaces as an
    error instead of a no-op.
    """

    participant = session.get(Participant, participant_id)

    if participant is None:
        return None, "not_found"

    unknown_fields = set(changes) - EDITABLE_FIELDS

    if unknown_fields:
        return None, f"Cannot update field(s): {sorted(unknown_fields)}"

    changes = dict(changes)

    if "email" in changes:

        new_email = changes["email"].strip().lower()

        if new_email != participant.email:

            existing = session.execute(
                select(Participant).where(Participant.email == new_email)
            ).scalar_one_or_none()

            if existing is not None:
                return None, (
                    f"{new_email} is already registered "
                    f"(participant {existing.id})"
                )

        changes["email"] = new_email

    if "company_id" in changes:

        if session.get(Company, changes["company_id"]) is None:
            return None, f"No company with id {changes['company_id']}"

    for field, new_value in changes.items():

        old_value = getattr(participant, field)

        if old_value == new_value:
            continue

        setattr(participant, field, new_value)

        session.add(
            ParticipantAuditLog(
                participant_id=participant.id,
                changed_by=changed_by,
                field=field,
                old_value=str(old_value) if old_value is not None else None,
                new_value=str(new_value) if new_value is not None else None,
                source=source,
            )
        )

    session.commit()
    session.refresh(participant)

    return participant, None


def set_active(
    session,
    participant_id: int,
    is_active: bool,
    changed_by: str,
    reason: str | None = None,
):
    """
    Deactivating never deletes the row - historical
    AttendanceRecords stay intact and attributable either way
    (see Participant.is_active in lr/db/models.py).
    """

    participant = session.get(Participant, participant_id)

    if participant is None:
        return None, "not_found"

    if participant.is_active == is_active:
        return participant, None

    old_value = participant.is_active
    participant.is_active = is_active

    session.add(
        ParticipantAuditLog(
            participant_id=participant.id,
            changed_by=changed_by,
            field="is_active",
            old_value=str(old_value),
            new_value=str(is_active),
            source=reason or "api",
        )
    )

    session.commit()
    session.refresh(participant)

    return participant, None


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

    deactivate_parser = subparsers.add_parser(
        "deactivate", help="Mark a participant inactive (never deletes)"
    )
    deactivate_parser.add_argument("--email", required=True)
    deactivate_parser.add_argument("--changed-by", default="manual_cli")
    deactivate_parser.add_argument("--reason", default=None)

    reactivate_parser = subparsers.add_parser(
        "reactivate", help="Mark a previously-deactivated participant active"
    )
    reactivate_parser.add_argument("--email", required=True)
    reactivate_parser.add_argument("--changed-by", default="manual_cli")
    reactivate_parser.add_argument("--reason", default=None)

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

    elif args.command in ("deactivate", "reactivate"):

        participant = session.execute(
            select(Participant).where(
                Participant.email == args.email.strip().lower()
            )
        ).scalar_one_or_none()

        if participant is None:
            Logger.error(f"No participant found with email: {args.email}")
        else:
            _, error = set_active(
                session,
                participant.id,
                is_active=(args.command == "reactivate"),
                changed_by=args.changed_by,
                reason=args.reason,
            )
            if error:
                Logger.error(error)
            else:
                Logger.success(f"{participant.name}: {args.command}d")

    session.close()


if __name__ == "__main__":
    main()
