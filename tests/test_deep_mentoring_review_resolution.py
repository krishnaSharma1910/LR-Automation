"""
=========================================================
Learning Report Automation

Module:
    test_deep_mentoring_review_resolution.py

Purpose:
    lr/deep_mentoring/review_resolution.py - resolving a single
    Deep Mentoring review row from the portal - against a real
    database, with throwaway rows removed afterwards.

Usage:
    pytest tests/test_deep_mentoring_review_resolution.py -v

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
    DeepMentoringAttendance,
    DeepMentoringReviewQueue,
    DeepMentoringRosterLink,
    Group,
    GroupMember,
    Participant,
    ScheduledSession,
)
from lr.db.session import get_session
from lr.deep_mentoring.review_resolution import (
    AlreadyResolvedError,
    InvalidResolutionError,
    ReviewRowNotFoundError,
    resolve_roster_link,
    resolve_zoom_attendee,
)

EMAIL_PREFIX = "pytest.dmresolve."
COMPANY_NAME = "Pytest Deep Mentoring Resolve Company"
GROUP_REF = "PYTEST-DM-RESOLVE-AI-01"
RESOLVED_BY = "pytest"


def _cleanup() -> None:

    session = get_session()

    group_ids = select(Group.id).where(Group.external_ref == GROUP_REF)
    session_ids = select(ScheduledSession.id).where(
        ScheduledSession.group_id.in_(group_ids)
    )
    participant_ids = select(Participant.id).where(
        Participant.email.like(f"{EMAIL_PREFIX}%")
    )

    session.query(DeepMentoringAttendance).filter(
        DeepMentoringAttendance.scheduled_session_id.in_(session_ids)
    ).delete(synchronize_session=False)
    session.query(DeepMentoringReviewQueue).filter(
        DeepMentoringReviewQueue.group_id.in_(group_ids)
    ).delete(synchronize_session=False)
    session.query(DeepMentoringRosterLink).filter(
        DeepMentoringRosterLink.group_id.in_(group_ids)
    ).delete(synchronize_session=False)
    session.query(ScheduledSession).filter(
        ScheduledSession.group_id.in_(group_ids)
    ).delete(synchronize_session=False)
    session.query(GroupMember).filter(
        GroupMember.group_id.in_(group_ids)
    ).delete(synchronize_session=False)
    session.query(Group).filter(Group.external_ref == GROUP_REF).delete(
        synchronize_session=False
    )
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

    company = Company(name=COMPANY_NAME, worksheet_name="Pytest DM Resolve")
    session.add(company)
    session.flush()

    def person(key, is_active=True):
        participant = Participant(
            company_id=company.id, name=f"Pytest DM {key}",
            email=f"{EMAIL_PREFIX}{key}@example-test.com", is_active=is_active,
        )
        session.add(participant)
        return participant

    alice = person("alice")
    inactive = person("inactive", is_active=False)
    session.flush()

    group = Group(
        name="Pytest DM Resolve Group", type=100000001,
        external_system="deep_mentoring", external_ref=GROUP_REF,
    )
    session.add(group)
    session.flush()

    session.add(GroupMember(group_id=group.id, participant_id=alice.id, added_by="pytest"))
    session.flush()
    session.add(DeepMentoringRosterLink(
        group_id=group.id, participant_id=alice.id,
        roster_email=alice.email, roster_name=alice.name,
        link_method="exact_email", link_score=100.0, imported_by="pytest",
    ))

    scheduled_session = ScheduledSession(group_id=group.id, sequence_number=1)
    session.add(scheduled_session)
    session.flush()

    zoom_review = DeepMentoringReviewQueue(
        group_id=group.id, scheduled_session_id=scheduled_session.id,
        kind="zoom_attendee", raw_name="Ally Snarl", raw_email=None,
        reason="No confident match.", candidates=[], minutes=30,
    )
    roster_review = DeepMentoringReviewQueue(
        group_id=group.id, scheduled_session_id=None,
        kind="roster_link", raw_name="Nobody Yet",
        raw_email=f"{EMAIL_PREFIX}nobody@example-test.com",
        reason="No exact name match.", candidates=[],
    )
    session.add_all([zoom_review, roster_review])
    session.commit()

    ids = {
        "alice": alice.id, "alice_email": alice.email,
        "inactive_email": inactive.email,
        "group_id": group.id, "session_id": scheduled_session.id,
        "zoom_review_id": zoom_review.id, "roster_review_id": roster_review.id,
    }
    session.close()

    try:
        yield ids
    finally:
        _cleanup()


# =========================================================
# resolve_zoom_attendee
# =========================================================

def test_assign_creates_attendance_and_resolves(world):

    db = get_session()
    row = resolve_zoom_attendee(
        db, world["zoom_review_id"], "assign", world["alice_email"], RESOLVED_BY,
    )
    db.close()

    assert row.resolved_at is not None
    assert row.resolved_by == RESOLVED_BY
    assert row.resolution == world["alice_email"]

    db = get_session()
    attendance = db.execute(
        select(DeepMentoringAttendance).where(
            DeepMentoringAttendance.scheduled_session_id == world["session_id"],
            DeepMentoringAttendance.participant_id == world["alice"],
        )
    ).scalar_one()
    db.close()

    assert attendance.minutes == 30
    assert "Ally Snarl" in attendance.source


def test_reject_resolves_without_attendance(world):

    db = get_session()
    row = resolve_zoom_attendee(db, world["zoom_review_id"], "reject", None, RESOLVED_BY)
    db.close()

    assert row.resolution == "reject"

    db = get_session()
    attendance = db.execute(
        select(DeepMentoringAttendance).where(
            DeepMentoringAttendance.scheduled_session_id == world["session_id"],
        )
    ).scalars().all()
    db.close()

    assert attendance == []


def test_assign_to_a_non_member_is_refused(world):

    db = get_session()
    try:
        with pytest.raises(InvalidResolutionError):
            resolve_zoom_attendee(
                db, world["zoom_review_id"], "assign",
                "not.a.member@example-test.com", RESOLVED_BY,
            )
    finally:
        db.close()


def test_assign_to_a_member_of_a_different_group_is_refused(world):
    """
    Matching is group-scoped by design - a resolution must not be
    able to escape that scope by naming someone who is a perfectly
    valid roster-linked member, just of a DIFFERENT Deep Mentoring
    group. This is the sharper version of the non-member test above:
    it proves the WHERE group_id == row.group_id clause in
    review_resolution.py actually bites, not just that an unknown
    email is refused.
    """

    other_group_ref = f"{GROUP_REF}-OTHER"
    other_participant_email = f"{EMAIL_PREFIX}othergroup@example-test.com"

    db = get_session()
    other_participant = Participant(
        company_id=db.execute(
            select(Company.id).where(Company.name == COMPANY_NAME)
        ).scalar_one(),
        name="Pytest DM Other Group Member",
        email=other_participant_email,
    )
    db.add(other_participant)
    db.flush()

    other_group = Group(
        name="Pytest DM Resolve Other Group", type=100000001,
        external_system="deep_mentoring", external_ref=other_group_ref,
    )
    db.add(other_group)
    db.flush()

    db.add(GroupMember(
        group_id=other_group.id, participant_id=other_participant.id, added_by="pytest",
    ))
    db.flush()
    db.add(DeepMentoringRosterLink(
        group_id=other_group.id, participant_id=other_participant.id,
        roster_email=other_participant.email, roster_name=other_participant.name,
        link_method="exact_email", link_score=100.0, imported_by="pytest",
    ))
    db.commit()
    other_group_id = other_group.id
    other_participant_id = other_participant.id
    db.close()

    try:
        db = get_session()
        try:
            with pytest.raises(InvalidResolutionError):
                resolve_zoom_attendee(
                    db, world["zoom_review_id"], "assign",
                    other_participant_email, RESOLVED_BY,
                )
        finally:
            db.close()
    finally:
        db = get_session()
        db.query(DeepMentoringRosterLink).filter_by(group_id=other_group_id).delete()
        db.query(GroupMember).filter_by(group_id=other_group_id).delete()
        db.query(Group).filter_by(id=other_group_id).delete()
        db.query(Participant).filter_by(id=other_participant_id).delete()
        db.commit()
        db.close()


def test_resolving_twice_is_refused(world):

    db = get_session()
    resolve_zoom_attendee(db, world["zoom_review_id"], "reject", None, RESOLVED_BY)
    db.close()

    db = get_session()
    try:
        with pytest.raises(AlreadyResolvedError):
            resolve_zoom_attendee(db, world["zoom_review_id"], "reject", None, RESOLVED_BY)
    finally:
        db.close()


def test_unknown_review_id_is_refused(world):

    db = get_session()
    try:
        with pytest.raises(ReviewRowNotFoundError):
            resolve_zoom_attendee(db, 999999999, "reject", None, RESOLVED_BY)
    finally:
        db.close()


def test_blank_resolved_by_is_refused(world):

    db = get_session()
    try:
        with pytest.raises(ValueError):
            resolve_zoom_attendee(db, world["zoom_review_id"], "reject", None, "   ")
    finally:
        db.close()


# =========================================================
# resolve_roster_link
# =========================================================

def test_assign_creates_membership_and_roster_link(world):

    new_participant_email = f"{EMAIL_PREFIX}nobody@example-test.com"

    db = get_session()
    participant = Participant(
        company_id=db.execute(
            select(Company.id).where(Company.name == COMPANY_NAME)
        ).scalar_one(),
        name="Nobody Yet Resolved", email=new_participant_email,
    )
    db.add(participant)
    db.commit()
    participant_id = participant.id
    db.close()

    db = get_session()
    row = resolve_roster_link(
        db, world["roster_review_id"], "assign", new_participant_email, RESOLVED_BY,
    )
    db.close()

    assert row.resolved_at is not None
    assert "manual_override" in row.resolution

    db = get_session()
    member = db.execute(
        select(GroupMember).where(
            GroupMember.group_id == world["group_id"],
            GroupMember.participant_id == participant_id,
        )
    ).scalar_one()
    link = db.execute(
        select(DeepMentoringRosterLink).where(
            DeepMentoringRosterLink.group_id == world["group_id"],
            DeepMentoringRosterLink.participant_id == participant_id,
        )
    ).scalar_one()
    db.close()

    assert member.added_by == RESOLVED_BY
    assert link.link_method == "manual_override"
    assert link.roster_name == "Nobody Yet"

    # cleanup this test's own extra participant
    db = get_session()
    db.query(DeepMentoringRosterLink).filter_by(
        group_id=world["group_id"], participant_id=participant_id,
    ).delete()
    db.query(GroupMember).filter_by(
        group_id=world["group_id"], participant_id=participant_id,
    ).delete()
    db.query(Participant).filter_by(id=participant_id).delete()
    db.commit()
    db.close()


def test_assign_to_an_inactive_participant_is_refused(world):

    db = get_session()
    try:
        with pytest.raises(InvalidResolutionError):
            resolve_roster_link(
                db, world["roster_review_id"], "assign",
                world["inactive_email"], RESOLVED_BY,
            )
    finally:
        db.close()


def test_reject_resolves_without_membership(world):

    db = get_session()
    row = resolve_roster_link(db, world["roster_review_id"], "reject", None, RESOLVED_BY)
    db.close()

    assert row.resolution == "reject"

    db = get_session()
    links = db.execute(
        select(DeepMentoringRosterLink).where(
            DeepMentoringRosterLink.group_id == world["group_id"],
        )
    ).scalars().all()
    db.close()

    # Only Alice's roster link (from fixture setup) - rejecting
    # never creates one for the rejected row.
    assert [link.roster_email for link in links] == [world["alice_email"]]
