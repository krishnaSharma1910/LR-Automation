"""
=========================================================
Learning Report Automation

Module:
    test_deep_mentoring_review_endpoints.py

Purpose:
    The Deep Mentoring GET/resolve/download endpoints
    (lr/api/routers/deep_mentoring.py) - groups, session review,
    roster-link review, both resolve endpoints, and the workbook
    download - against a real database with throwaway rows removed
    afterwards.

Usage:
    pytest tests/test_deep_mentoring_review_endpoints.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from lr.api.app import app
from lr.api.routers.send_engine import ENABLED_ENV
from lr.db import user_admin
from lr.db.models import (
    Company,
    DeepMentoringAttendance,
    DeepMentoringReviewQueue,
    DeepMentoringRosterLink,
    Group,
    GroupMember,
    Participant,
    ScheduledSession,
    User,
)
from lr.db.session import get_session

client = TestClient(app)

EMAIL_PREFIX = "pytest.dmreviewep."
COMPANY_NAME = "Pytest Deep Mentoring Review Endpoint Company"
GROUP_REF = "PYTEST-DM-REVIEWEP-AI-01"
ACCOUNT_EMAIL_PREFIX = "pytest.dmreviewep.acct."
PASSWORD = "PytestDmReviewEpOnly123!"
ADMIN_EMAIL = f"{ACCOUNT_EMAIL_PREFIX}admin@nasscomfoundation.org"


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


def _cleanup_accounts():
    session = get_session()
    session.query(User).filter(
        User.email.like(f"{ACCOUNT_EMAIL_PREFIX}%")
    ).delete(synchronize_session=False)
    session.commit()
    session.close()


@pytest.fixture(scope="module")
def tokens():

    _cleanup_accounts()
    previous_switch = os.environ.get(ENABLED_ENV)

    accounts = {
        "admin": ADMIN_EMAIL,
        "send_engine": f"{ACCOUNT_EMAIL_PREFIX}sendengine@nasscomfoundation.org",
    }
    result = {}

    try:
        for role, email in accounts.items():
            session = get_session()
            _, error = user_admin.create_user(session, email, PASSWORD, role=role)
            session.close()
            assert error is None, error

            response = client.post(
                "/auth/login", json={"email": email, "password": PASSWORD}
            )
            assert response.status_code == 200, response.text
            result[role] = response.json()["access_token"]

        yield result

    finally:
        _cleanup_accounts()
        if previous_switch is None:
            os.environ.pop(ENABLED_ENV, None)
        else:
            os.environ[ENABLED_ENV] = previous_switch


@pytest.fixture
def world():

    _cleanup()
    session = get_session()

    company = Company(name=COMPANY_NAME, worksheet_name="Pytest DM ReviewEp")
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
    session.flush()

    group = Group(
        name="Pytest DM ReviewEp Group", type=100000001,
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

    roster_review = DeepMentoringReviewQueue(
        group_id=group.id, scheduled_session_id=None, kind="roster_link",
        raw_name="Roster Question", raw_email=f"{EMAIL_PREFIX}rosterq@example-test.com",
        reason="No exact name match.", candidates=[],
    )
    session.add(roster_review)

    scheduled_session = ScheduledSession(group_id=group.id, sequence_number=1)
    session.add(scheduled_session)
    session.flush()

    zoom_review = DeepMentoringReviewQueue(
        group_id=group.id, scheduled_session_id=scheduled_session.id,
        kind="zoom_attendee", raw_name="Zoom Question", raw_email=None,
        reason="No confident match.", candidates=[], minutes=12,
    )
    session.add(zoom_review)
    session.commit()

    ids = {
        "alice_email": alice.email, "group_id": group.id,
        "session_id": scheduled_session.id,
        "roster_review_id": roster_review.id, "zoom_review_id": zoom_review.id,
    }
    session.close()

    try:
        yield ids
    finally:
        _cleanup()


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_list_groups_includes_ours(world, tokens):

    response = client.get("/deep-mentoring/groups", headers=_auth(tokens["admin"]))
    assert response.status_code == 200, response.text
    ids = {row["id"] for row in response.json()}
    assert world["group_id"] in ids


def test_review_sessions_lists_our_bucket_with_context(world, tokens):

    response = client.get("/deep-mentoring/review/sessions", headers=_auth(tokens["admin"]))
    assert response.status_code == 200, response.text
    ours = [row for row in response.json() if row["session_id"] == world["session_id"]]
    assert len(ours) == 1
    assert ours[0]["group_id"] == world["group_id"]
    assert ours[0]["group_name"] == "Pytest DM ReviewEp Group"
    assert ours[0]["sequence_number"] == 1
    assert ours[0]["open_count"] == 1


def test_review_sessions_drops_a_bucket_once_fully_resolved(world, tokens):

    resolve = client.post(
        f"/deep-mentoring/review/zoom-attendee/{world['zoom_review_id']}/resolve",
        json={"action": "reject"},
        headers=_auth(tokens["admin"]),
    )
    assert resolve.status_code == 200, resolve.text

    response = client.get("/deep-mentoring/review/sessions", headers=_auth(tokens["admin"]))
    assert response.status_code == 200, response.text
    ids = {row["session_id"] for row in response.json()}
    assert world["session_id"] not in ids


def test_session_review_returns_the_open_zoom_row(world, tokens):

    response = client.get(
        f"/deep-mentoring/sessions/{world['session_id']}/review",
        headers=_auth(tokens["admin"]),
    )
    assert response.status_code == 200, response.text
    rows = response.json()
    assert len(rows) == 1
    assert rows[0]["raw_name"] == "Zoom Question"
    assert rows[0]["minutes"] == 12


def test_resolve_zoom_attendee_via_http(world, tokens):

    response = client.post(
        f"/deep-mentoring/review/zoom-attendee/{world['zoom_review_id']}/resolve",
        json={"action": "reject"},
        headers=_auth(tokens["admin"]),
    )
    assert response.status_code == 200, response.text
    assert response.json()["resolution"] == "reject"

    # Provenance: resolved_by is the actual signed-in account, read
    # from the bearer token - never a constant like "admin" or "api" -
    # same rule as resolutions.csv's resolved_by and the roster
    # import's imported_by.
    assert response.json()["resolved_by"] == ADMIN_EMAIL

    again = client.get(
        f"/deep-mentoring/sessions/{world['session_id']}/review",
        headers=_auth(tokens["admin"]),
    )
    assert again.json() == []


def test_resolve_zoom_attendee_is_403_for_non_admin(world, tokens):

    response = client.post(
        f"/deep-mentoring/review/zoom-attendee/{world['zoom_review_id']}/resolve",
        json={"action": "reject"},
        headers=_auth(tokens["send_engine"]),
    )
    assert response.status_code == 403


def test_roster_link_review_returns_the_open_row(world, tokens):

    response = client.get("/deep-mentoring/roster-links/review", headers=_auth(tokens["admin"]))
    assert response.status_code == 200, response.text
    ours = [row for row in response.json() if row["id"] == world["roster_review_id"]]
    assert len(ours) == 1
    assert ours[0]["raw_name"] == "Roster Question"


def test_resolve_roster_link_via_http(world, tokens):

    response = client.post(
        f"/deep-mentoring/review/roster-link/{world['roster_review_id']}/resolve",
        json={"action": "reject"},
        headers=_auth(tokens["admin"]),
    )
    assert response.status_code == 200, response.text
    assert response.json()["resolution"] == "reject"
    assert response.json()["resolved_by"] == ADMIN_EMAIL


def test_resolve_unknown_review_id_is_404(world, tokens):

    response = client.post(
        "/deep-mentoring/review/zoom-attendee/999999999/resolve",
        json={"action": "reject"},
        headers=_auth(tokens["admin"]),
    )
    assert response.status_code == 404


def test_resolve_an_already_resolved_row_is_409(world, tokens):

    first = client.post(
        f"/deep-mentoring/review/roster-link/{world['roster_review_id']}/resolve",
        json={"action": "reject"},
        headers=_auth(tokens["admin"]),
    )
    assert first.status_code == 200

    second = client.post(
        f"/deep-mentoring/review/roster-link/{world['roster_review_id']}/resolve",
        json={"action": "reject"},
        headers=_auth(tokens["admin"]),
    )
    assert second.status_code == 409


def test_download_workbook_returns_an_xlsx(world, tokens):

    response = client.get("/deep-mentoring/workbook", headers=_auth(tokens["admin"]))
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert len(response.content) > 0
