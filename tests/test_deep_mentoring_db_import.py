"""
=========================================================
Learning Report Automation

Module:
    test_deep_mentoring_db_import.py

Purpose:
    lr/deep_mentoring/db_import.py - Deep Mentoring Phase 2's
    write path - against a real database, with throwaway rows
    removed afterwards. Covers group/group_members upsert
    idempotency, the unlinked-row-becomes-a-review-row path, and
    that a blank imported_by is refused (same provenance
    requirement as resolutions.csv's resolved_by). Never touches
    attendance_records/reporting_cycles/unmatched_attendees -
    this module doesn't either.

Usage:
    pytest tests/test_deep_mentoring_db_import.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import pytest
from sqlalchemy import select

from lr.db.models import (
    Company,
    DeepMentoringReviewQueue,
    DeepMentoringRosterLink,
    Group,
    GroupMember,
    Participant,
)
from lr.db.session import get_session
from lr.deep_mentoring.db_import import import_roster_links
from lr.deep_mentoring.roster_linker import RosterLink, link_roster_row

EMAIL_PREFIX = "pytest.dmimport."
COMPANY_NAME = "Pytest Deep Mentoring Import Company"
GROUP_REF_PREFIX = "PYTEST-DM-"
IMPORTED_BY = "pytest"


def _cleanup() -> None:

    session = get_session()

    group_ids = select(Group.id).where(
        Group.external_ref.like(f"{GROUP_REF_PREFIX}%")
    )
    participant_ids = select(Participant.id).where(
        Participant.email.like(f"{EMAIL_PREFIX}%")
    )

    session.query(DeepMentoringReviewQueue).filter(
        DeepMentoringReviewQueue.group_id.in_(group_ids)
    ).delete(synchronize_session=False)
    session.query(DeepMentoringRosterLink).filter(
        DeepMentoringRosterLink.group_id.in_(group_ids)
    ).delete(synchronize_session=False)
    session.query(GroupMember).filter(
        GroupMember.group_id.in_(group_ids)
    ).delete(synchronize_session=False)
    session.query(Group).filter(
        Group.external_ref.like(f"{GROUP_REF_PREFIX}%")
    ).delete(synchronize_session=False)
    session.query(Participant).filter(
        Participant.email.like(f"{EMAIL_PREFIX}%")
    ).delete(synchronize_session=False)
    session.query(Company).filter_by(name=COMPANY_NAME).delete()

    session.commit()
    session.close()


@pytest.fixture
def world():

    _cleanup()
    session = get_session()

    company = Company(name=COMPANY_NAME, worksheet_name="Pytest DM Import")
    session.add(company)
    session.flush()

    def person(key):
        participant = Participant(
            company_id=company.id, name=f"Pytest DM {key}",
            email=f"{EMAIL_PREFIX}{key}@example-test.com",
        )
        session.add(participant)
        return participant

    alice = person("alice")
    bob = person("bob")
    session.commit()

    ids = {
        "alice": alice.id, "alice_email": alice.email,
        "bob": bob.id, "bob_email": bob.email,
        "company_id": company.id,
    }
    session.close()

    try:
        yield ids
    finally:
        _cleanup()


def _participant_dict(participant_id, name, email):
    return {
        "id": participant_id, "name": name, "email": email,
        "company_name": COMPANY_NAME, "worksheet_name": "Pytest DM Import",
    }


def _linked(participant_id, name, email, group, method="exact_email", score=95.0):

    roster_row = {"name": name, "email": email, "group": group, "technology": "AI"}

    return RosterLink(
        roster_row, _participant_dict(participant_id, name, email), method, score,
    )


def _unlinked(name, email, group, reason="No exact name match and no exact email match."):

    roster_row = {"name": name, "email": email, "group": group, "technology": "AI"}

    return RosterLink(
        roster_row, None, "unlinked", None, review=True, review_reason=reason,
        candidates=[{
            "candidate_name": "Someone Else", "candidate_email": "someone@example.com",
            "name_score": 40.0, "username_score": 30.0, "score": 40.0,
        }],
    )


# =========================================================
# linked rows -> groups + group_members
# =========================================================

def test_linked_row_creates_group_and_member(world):

    group_code = f"{GROUP_REF_PREFIX}A"
    links = [_linked(world["alice"], "Alice", world["alice_email"], group_code)]

    db = get_session()
    summary = import_roster_links(db, links, IMPORTED_BY)
    db.close()

    assert summary["groups_created"] == 1
    assert summary["members_created"] == 1
    assert summary["roster_links_created"] == 1
    assert summary["unlinked"] == 0

    db = get_session()
    group = db.execute(
        select(Group).where(Group.external_ref == group_code)
    ).scalar_one()

    assert group.type == 100000001
    assert group.external_system == "deep_mentoring"

    member = db.execute(
        select(GroupMember).where(
            GroupMember.group_id == group.id,
            GroupMember.participant_id == world["alice"],
        )
    ).scalar_one()
    assert member.added_by == IMPORTED_BY

    roster_link = db.execute(
        select(DeepMentoringRosterLink).where(
            DeepMentoringRosterLink.group_id == group.id,
            DeepMentoringRosterLink.participant_id == world["alice"],
        )
    ).scalar_one()
    assert roster_link.roster_email == world["alice_email"]
    assert roster_link.roster_name == "Alice"
    assert roster_link.link_method == "exact_email"
    assert roster_link.imported_by == IMPORTED_BY
    db.close()


def test_rerun_with_a_changed_roster_name_updates_the_roster_link(world):
    """The roster's own free-text name can change between imports
    (a typo fixed, a name change) even though the participant it
    resolves to doesn't - the roster link should reflect the LATEST
    import, not the first one."""

    group_code = f"{GROUP_REF_PREFIX}RENAME"

    db = get_session()
    import_roster_links(
        db, [_linked(world["alice"], "Alice Old Name", world["alice_email"], group_code)],
        IMPORTED_BY,
    )
    db.close()

    db = get_session()
    summary = import_roster_links(
        db, [_linked(world["alice"], "Alice New Name", world["alice_email"], group_code)],
        IMPORTED_BY,
    )
    db.close()

    assert summary["roster_links_created"] == 0
    assert summary["roster_links_updated"] == 1

    db = get_session()
    group = db.execute(
        select(Group).where(Group.external_ref == group_code)
    ).scalar_one()
    roster_link = db.execute(
        select(DeepMentoringRosterLink).where(
            DeepMentoringRosterLink.group_id == group.id,
            DeepMentoringRosterLink.participant_id == world["alice"],
        )
    ).scalar_one()
    db.close()

    assert roster_link.roster_name == "Alice New Name"


def test_two_roster_rows_same_group_share_one_group_row(world):

    group_code = f"{GROUP_REF_PREFIX}B"
    links = [
        _linked(world["alice"], "Alice", world["alice_email"], group_code),
        _linked(world["bob"], "Bob", world["bob_email"], group_code),
    ]

    db = get_session()
    summary = import_roster_links(db, links, IMPORTED_BY)
    db.close()

    assert summary["groups_created"] == 1
    assert summary["members_created"] == 2

    db = get_session()
    groups = db.execute(
        select(Group).where(Group.external_ref == group_code)
    ).scalars().all()
    assert len(groups) == 1
    db.close()


# =========================================================
# unlinked rows -> review queue, never a group membership
# =========================================================

def test_unlinked_row_creates_review_queue_row_not_a_membership(world):

    group_code = f"{GROUP_REF_PREFIX}C"
    links = [_unlinked("Nobody Yet", "nobody.yet@example-test.com", group_code)]

    db = get_session()
    summary = import_roster_links(db, links, IMPORTED_BY)
    db.close()

    assert summary["unlinked"] == 1
    assert summary["review_rows_created"] == 1
    assert summary["members_created"] == 0

    db = get_session()
    group = db.execute(
        select(Group).where(Group.external_ref == group_code)
    ).scalar_one()

    members = db.execute(
        select(GroupMember).where(GroupMember.group_id == group.id)
    ).scalars().all()
    assert members == []

    review_row = db.execute(
        select(DeepMentoringReviewQueue).where(
            DeepMentoringReviewQueue.group_id == group.id
        )
    ).scalar_one()
    assert review_row.kind == "roster_link"
    assert review_row.scheduled_session_id is None
    assert review_row.raw_name == "Nobody Yet"
    assert review_row.resolved_at is None
    db.close()


# =========================================================
# idempotency - re-running the same import creates nothing new
# =========================================================

def test_rerunning_import_creates_no_duplicates(world):

    group_code = f"{GROUP_REF_PREFIX}D"
    links = [
        _linked(world["alice"], "Alice", world["alice_email"], group_code),
        _unlinked("Nobody Yet", "nobody.yet@example-test.com", group_code),
    ]

    db = get_session()
    first = import_roster_links(db, links, IMPORTED_BY)
    db.close()

    db = get_session()
    second = import_roster_links(db, links, IMPORTED_BY)
    db.close()

    # groups_created/reused count DISTINCT groups - both roster rows
    # share group_code, so it's one group either way.
    assert first["groups_created"] == 1
    assert first["groups_reused"] == 0
    assert first["members_created"] == 1
    assert first["roster_links_created"] == 1
    assert first["review_rows_created"] == 1

    assert second["groups_created"] == 0
    assert second["groups_reused"] == 1
    assert second["members_created"] == 0
    assert second["members_existing"] == 1
    assert second["roster_links_created"] == 0
    assert second["roster_links_updated"] == 1
    assert second["review_rows_created"] == 0
    assert second["review_rows_existing"] == 1
    assert second["review_rows_resolved"] == 0

    db = get_session()
    group = db.execute(
        select(Group).where(Group.external_ref == group_code)
    ).scalar_one()
    members = db.execute(
        select(GroupMember).where(GroupMember.group_id == group.id)
    ).scalars().all()
    review_rows = db.execute(
        select(DeepMentoringReviewQueue).where(
            DeepMentoringReviewQueue.group_id == group.id
        )
    ).scalars().all()
    db.close()

    assert len(members) == 1
    assert len(review_rows) == 1


# =========================================================
# a row that was unlinked and is now linked (e.g. Krishna added a
# roster_overrides.csv entry) gets its open review row RESOLVED,
# not left open and not duplicated
# =========================================================

def test_a_row_that_becomes_linked_resolves_its_open_review_row(world):

    group_code = f"{GROUP_REF_PREFIX}F"
    name, email = "Alice", world["alice_email"]

    db = get_session()
    first = import_roster_links(
        db, [_unlinked(name, email, group_code)], IMPORTED_BY,
    )
    db.close()
    assert first["review_rows_created"] == 1

    # Same roster row, now linked - as roster_overrides.csv would
    # produce via roster_linker.apply_roster_overrides().
    db = get_session()
    second = import_roster_links(
        db, [_linked(world["alice"], name, email, group_code, method="manual_override")],
        IMPORTED_BY,
    )
    db.close()

    assert second["members_created"] == 1
    assert second["review_rows_resolved"] == 1
    assert second["review_rows_created"] == 0

    db = get_session()
    group = db.execute(
        select(Group).where(Group.external_ref == group_code)
    ).scalar_one()
    review_row = db.execute(
        select(DeepMentoringReviewQueue).where(
            DeepMentoringReviewQueue.group_id == group.id
        )
    ).scalar_one()
    db.close()

    assert review_row.resolved_at is not None
    assert review_row.resolved_by == IMPORTED_BY
    assert "manual_override" in review_row.resolution
    assert "Alice" in review_row.resolution


def test_resolving_a_review_row_does_not_reopen_it_on_a_later_run(world):

    group_code = f"{GROUP_REF_PREFIX}G"
    name, email = "Alice", world["alice_email"]

    db = get_session()
    import_roster_links(db, [_unlinked(name, email, group_code)], IMPORTED_BY)
    db.close()

    db = get_session()
    import_roster_links(
        db, [_linked(world["alice"], name, email, group_code, method="manual_override")],
        IMPORTED_BY,
    )
    db.close()

    # Re-running with the row still linked must not touch the
    # already-resolved review row again.
    db = get_session()
    third = import_roster_links(
        db, [_linked(world["alice"], name, email, group_code, method="manual_override")],
        IMPORTED_BY,
    )
    db.close()

    assert third["review_rows_resolved"] == 0
    assert third["members_existing"] == 1

    db = get_session()
    group = db.execute(
        select(Group).where(Group.external_ref == group_code)
    ).scalar_one()
    review_rows = db.execute(
        select(DeepMentoringReviewQueue).where(
            DeepMentoringReviewQueue.group_id == group.id
        )
    ).scalars().all()
    db.close()

    assert len(review_rows) == 1
    assert review_rows[0].resolved_at is not None


# =========================================================
# provenance
# =========================================================

def test_blank_imported_by_is_refused(world):

    group_code = f"{GROUP_REF_PREFIX}E"
    links = [_linked(world["alice"], "Alice", world["alice_email"], group_code)]

    db = get_session()
    try:
        with pytest.raises(ValueError):
            import_roster_links(db, links, "   ")
    finally:
        db.close()


# =========================================================
# surname check (roster_linker.surname_corroborates) applies to
# new links only - an existing link is never recomputed
# =========================================================

def _surname_mismatch_link(world, group_code):
    """The real linker's verdict on a roster row whose exact email
    belongs to someone sharing only the first name."""

    roster_row = {
        "name": "Anvikara Zelthorne", "email": world["alice_email"],
        "group": group_code, "technology": "AI", "organization": "",
    }

    link = link_roster_row(roster_row, [
        _participant_dict(world["alice"], "Anvikara Pellowarth", world["alice_email"]),
    ])

    assert link.method == "unlinked"
    assert getattr(link, "review_code", None) == "email_surname_mismatch"

    return link


def _review_rows(db, group_code):
    group = db.execute(select(Group).where(Group.external_ref == group_code)).scalar_one()
    return group, db.execute(
        select(DeepMentoringReviewQueue).where(DeepMentoringReviewQueue.group_id == group.id)
    ).scalars().all()


def test_a_new_surname_mismatch_goes_to_the_review_queue(world):

    group_code = f"{GROUP_REF_PREFIX}SURNAME-NEW"

    db = get_session()
    summary = import_roster_links(db, [_surname_mismatch_link(world, group_code)], IMPORTED_BY)
    db.close()

    assert summary["unlinked"] == 1
    assert summary["review_rows_created"] == 1
    assert summary["members_created"] == 0
    assert summary["existing_links_kept"] == 0

    db = get_session()
    _, reviews = _review_rows(db, group_code)
    db.close()

    assert len(reviews) == 1
    assert reviews[0].kind == "roster_link"
    assert "email matches, surname differs" in reviews[0].reason.lower()


def test_an_existing_link_is_kept_when_the_surname_check_would_now_reject_it(world):
    """Linked by an earlier import under the old rule. Re-importing
    the same roster must not unlink it, touch its roster link, or
    raise a review row for it."""

    group_code = f"{GROUP_REF_PREFIX}SURNAME-OLD"

    db = get_session()
    import_roster_links(
        db, [_linked(world["alice"], "Anvikara Zelthorne", world["alice_email"], group_code, score=70.3)],
        "earlier-import",
    )
    db.close()

    db = get_session()
    group = db.execute(select(Group).where(Group.external_ref == group_code)).scalar_one()
    before = db.execute(
        select(DeepMentoringRosterLink).where(DeepMentoringRosterLink.group_id == group.id)
    ).scalar_one()
    before = (before.participant_id, before.roster_email, before.roster_name,
              before.link_method, before.link_score, before.imported_by, before.imported_at)
    db.close()

    db = get_session()
    summary = import_roster_links(db, [_surname_mismatch_link(world, group_code)], IMPORTED_BY)
    db.close()

    assert summary["existing_links_kept"] == 1
    assert summary["unlinked"] == 0
    assert summary["review_rows_created"] == 0

    db = get_session()
    group, reviews = _review_rows(db, group_code)
    after = db.execute(
        select(DeepMentoringRosterLink).where(DeepMentoringRosterLink.group_id == group.id)
    ).scalar_one()
    members = db.execute(select(GroupMember).where(GroupMember.group_id == group.id)).scalars().all()
    db.close()

    assert reviews == []
    assert [m.participant_id for m in members] == [world["alice"]]
    assert (after.participant_id, after.roster_email, after.roster_name,
            after.link_method, after.link_score, after.imported_by, after.imported_at) == before
