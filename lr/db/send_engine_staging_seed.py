"""
=========================================================
Learning Report Automation

Module:
    send_engine_staging_seed.py

Purpose:
    Seeds the send-engine STAGING database with the same test
    groups and test participants the Campaign Send Engine uses in
    Dataverse today (contract D9, items 2 and 5), so any difference
    after the swap is attributable to the swap, not to the data.

    The seed file is supplied by the Power Platform stream and is
    NOT committed: it holds real inboxes (Gmail plus-addresses).

    It refuses to write anywhere that could be production:

    - The target host must match --expect-host exactly. The local
      .env points at localhost, so a missing override fails here
      rather than seeding the wrong database.
    - The database must hold no participant outside the seed file.
      Production holds the real roster, so it always fails this. So
      does an ordinary Neon branch of production, which copies all
      of that data. The staging branch must be schema-only - see
      SEND_ENGINE_STAGING.md.

    A dry run by default. --commit writes. Participants are created
    through participant_admin.create_participant (contract clause
    3), so each one has an audit row tagged with this tool.
    Re-running is safe: anything already present is left alone.

Seed file:
    {
      "groups": [
        {"external_ref": "<Dataverse Group GUID>", "name": "...",
         "type": 100000000}
      ],
      "participants": [
        {"name": "...", "email": "someone+wwrt1@gmail.com",
         "company": "...", "is_spoc": false,
         "groups": ["<Dataverse Group GUID>", ...]}
      ]
    }

Usage:
    DATABASE_URL=<staging branch URL> python -m lr.db.send_engine_staging_seed \\
        --file <seed.json> --expect-host <staging host> [--commit]

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import argparse
import json
import re
from pathlib import Path

from sqlalchemy import func, select

from lr.core.logger import Logger
from lr.core.option_sets import EXTERNAL_SYSTEM_DATAVERSE, GROUP_TYPES
from lr.db.models import Company, Group, GroupMember, Participant
from lr.db.participant_admin import create_participant
from lr.db.session import get_session

SEED_SOURCE = "send_engine_staging_seed"

GUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)


def validate_seed(seed: dict) -> list[str]:
    """Every problem in the file, not just the first."""

    errors = []
    groups = seed.get("groups")
    participants = seed.get("participants")

    if not isinstance(groups, list) or not groups:
        errors.append("'groups' must be a non-empty list")
        groups = []

    if not isinstance(participants, list) or not participants:
        errors.append("'participants' must be a non-empty list")
        participants = []

    refs = set()

    for index, group in enumerate(groups):
        ref = str(group.get("external_ref", "")).lower()

        if not GUID_RE.match(ref):
            errors.append(f"groups[{index}]: external_ref is not a GUID")
        elif ref in refs:
            errors.append(f"groups[{index}]: duplicate external_ref {ref}")

        refs.add(ref)

        if not str(group.get("name", "")).strip():
            errors.append(f"groups[{index}]: name is empty")

        if group.get("type") not in GROUP_TYPES:
            errors.append(f"groups[{index}]: type must be one of {sorted(GROUP_TYPES)}")

    emails = set()

    for index, person in enumerate(participants):
        email = str(person.get("email", "")).strip().lower()

        if "@" not in email:
            errors.append(f"participants[{index}]: email is missing or invalid")
        elif email in emails:
            errors.append(f"participants[{index}]: duplicate email")

        emails.add(email)

        for field in ("name", "company"):
            if not str(person.get(field, "")).strip():
                errors.append(f"participants[{index}]: {field} is empty")

        if not isinstance(person.get("is_spoc"), bool):
            errors.append(f"participants[{index}]: is_spoc must be true or false")

        member_of = person.get("groups")

        if not isinstance(member_of, list) or not member_of:
            errors.append(f"participants[{index}]: groups must be a non-empty list")
            continue

        for ref in member_of:
            if str(ref).lower() not in refs:
                errors.append(f"participants[{index}]: unknown group {ref}")

    return errors


def seed_emails(seed: dict) -> set[str]:
    return {str(p["email"]).strip().lower() for p in seed["participants"]}


def foreign_participant_count(session, allowed_emails: set[str]) -> int:
    """How many participants this database holds that the seed file
    doesn't. Counted, never listed: on the wrong database these are
    real people."""

    return session.execute(
        select(func.count(Participant.id)).where(
            Participant.email.not_in(allowed_emails)
        )
    ).scalar_one()


def apply_seed(session, seed: dict) -> dict:

    created = {"companies": 0, "participants": 0, "groups": 0, "memberships": 0}

    companies = {}

    for name in sorted({p["company"].strip() for p in seed["participants"]}):
        company = session.execute(
            select(Company).where(Company.name == name)
        ).scalar_one_or_none()

        if company is None:
            company = Company(name=name, worksheet_name=name[:31], active=True)
            session.add(company)
            session.commit()
            created["companies"] += 1

        companies[name] = company

    groups = {}

    for entry in seed["groups"]:
        ref = entry["external_ref"].lower()

        group = session.execute(
            select(Group).where(
                Group.external_system == EXTERNAL_SYSTEM_DATAVERSE,
                Group.external_ref == ref,
            )
        ).scalar_one_or_none()

        if group is None:
            group = Group(
                name=entry["name"].strip(),
                type=entry["type"],
                external_system=EXTERNAL_SYSTEM_DATAVERSE,
                external_ref=ref,
            )
            session.add(group)
            session.commit()
            created["groups"] += 1

        groups[ref] = group

    for person in seed["participants"]:
        email = person["email"].strip().lower()

        participant = session.execute(
            select(Participant).where(Participant.email == email)
        ).scalar_one_or_none()

        if participant is None:
            participant, error = create_participant(
                session,
                name=person["name"].strip(),
                email=email,
                company_id=companies[person["company"].strip()].id,
                is_spoc=person["is_spoc"],
                changed_by=SEED_SOURCE,
                source=SEED_SOURCE,
            )

            if error:
                raise RuntimeError(error)

            created["participants"] += 1

        for ref in person["groups"]:
            group = groups[ref.lower()]

            if session.get(GroupMember, (group.id, participant.id)) is None:
                session.add(
                    GroupMember(
                        group_id=group.id,
                        participant_id=participant.id,
                        added_by=SEED_SOURCE,
                    )
                )
                session.commit()
                created["memberships"] += 1

    return created


def group_summary(session) -> list[dict]:
    """What each group resolves to - the numbers the by-hand curl
    check (D9 item 3) must reproduce."""

    rows = session.execute(
        select(
            Group.name,
            Group.external_ref,
            func.count(Participant.id),
            func.count(Participant.id).filter(Participant.is_spoc.is_(True)),
        )
        .outerjoin(GroupMember, GroupMember.group_id == Group.id)
        .outerjoin(
            Participant,
            (Participant.id == GroupMember.participant_id)
            & Participant.is_active.is_(True),
        )
        .group_by(Group.id)
        .order_by(Group.name)
    ).all()

    return [
        {"name": name, "external_ref": ref, "active_members": members, "spocs": spocs}
        for name, ref, members, spocs in rows
    ]


def main():

    parser = argparse.ArgumentParser(description="Seed the send-engine staging database")
    parser.add_argument("--file", required=True, type=Path)
    parser.add_argument("--expect-host", required=True)
    parser.add_argument("--commit", action="store_true")
    args = parser.parse_args()

    seed = json.loads(args.file.read_text(encoding="utf-8"))

    errors = validate_seed(seed)

    if errors:
        for error in errors:
            Logger.error(error)
        raise SystemExit(1)

    session = get_session()

    try:
        host = session.get_bind().url.host
        Logger.info(f"Target database host: {host}")

        if host != args.expect_host:
            Logger.error(f"Refusing: host {host!r} is not --expect-host {args.expect_host!r}")
            raise SystemExit(1)

        foreign = foreign_participant_count(session, seed_emails(seed))

        if foreign:
            Logger.error(
                f"Refusing: this database holds {foreign} participant(s) that are "
                "not in the seed file. A staging database must not contain the real "
                "roster - create the Neon branch schema-only (SEND_ENGINE_STAGING.md)."
            )
            raise SystemExit(1)

        if not args.commit:
            Logger.info(
                f"Dry run: would seed {len(seed['groups'])} group(s) and "
                f"{len(seed['participants'])} participant(s). Re-run with --commit."
            )
            return

        created = apply_seed(session, seed)
        Logger.success(f"Seeded: {created}")

        total = session.execute(select(func.count(Participant.id))).scalar_one()
        Logger.info(f"Participants in this database: {total}")

        for row in group_summary(session):
            Logger.info(
                f"  {row['name']} ({row['external_ref']}): "
                f"{row['active_members']} active, {row['spocs']} SPOC"
            )

    finally:
        session.close()


if __name__ == "__main__":
    main()
