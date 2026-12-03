"""
=========================================================
Learning Report Automation

Module:
    test_graph_meetings.py

Purpose:
    POST /sessions/{id}/meeting (lr/api/routers/graph_meetings.py)
    against a real database, with lr.graph.client.create_teams_meeting
    monkeypatched so nothing here calls the real Graph API. Covers
    the schedulable guard (409), the role check (admin only, not
    send_engine), the 404/502 mappings, and item C's idempotency:
    a repeat POST returns the existing meeting without calling Graph
    again.

Usage:
    pytest tests/test_graph_meetings.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from lr.api.app import app
from lr.api.services import graph_meeting_service
from lr.db import user_admin
from lr.db.models import ScheduledSession, User
from lr.db.session import get_session

client = TestClient(app)

PASSWORD = "PytestGraphMeetingOnly123!"
ACCOUNTS = {
    "admin": "pytest.graphmeeting.admin@nasscomfoundation.org",
    "send_engine": "pytest.graphmeeting.sendengine@nasscomfoundation.org",
}

EXTERNAL_REF_PREFIX = "e0000000-0000-4000-8000-00000000"

FAKE_GRAPH_RESULT = {
    "graph_event_id": "event-123",
    "graph_online_meeting_id": "online-meeting-123",
    "graph_join_url": "https://teams.microsoft.com/l/meetup/fake",
    "graph_ical_uid": "ical-123",
}


def _cleanup() -> None:
    session = get_session()
    session.query(ScheduledSession).filter(
        ScheduledSession.external_ref.like(f"{EXTERNAL_REF_PREFIX}%")
    ).delete(synchronize_session=False)
    session.query(User).filter(User.email.in_(ACCOUNTS.values())).delete(
        synchronize_session=False
    )
    session.commit()
    session.close()


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def world():
    _cleanup()

    try:
        session = get_session()

        schedulable = ScheduledSession(
            external_system="dataverse",
            external_ref=f"{EXTERNAL_REF_PREFIX}0001",
            subject="Test Subject",
            webinar_title="Test Webinar",
            starts_at=datetime(2026, 9, 10, 9, 30, tzinfo=timezone.utc),
            ends_at=datetime(2026, 9, 10, 10, 30, tzinfo=timezone.utc),
        )
        # The D23 fallback-stub shape: only external_ref set, nothing
        # else - exactly the case create_meeting_for_session must
        # refuse with a 409 rather than crash on a null subject.
        stub = ScheduledSession(
            external_system="dataverse",
            external_ref=f"{EXTERNAL_REF_PREFIX}0002",
        )
        session.add_all([schedulable, stub])
        session.commit()

        ids = {"schedulable": schedulable.id, "stub": stub.id}
        session.close()

        tokens = {}
        for role, email in ACCOUNTS.items():
            session = get_session()
            _, error = user_admin.create_user(session, email, PASSWORD, role=role)
            session.close()
            assert error is None, error

            response = client.post(
                "/auth/login", json={"email": email, "password": PASSWORD}
            )
            assert response.status_code == 200, response.text
            tokens[role] = response.json()["access_token"]

        yield {"ids": ids, "tokens": tokens}

    finally:
        _cleanup()


def test_unknown_session_id_is_404(world):
    response = client.post(
        "/sessions/999999999/meeting", headers=_auth(world["tokens"]["admin"])
    )
    assert response.status_code == 404


def test_send_engine_role_cannot_create_meetings(world):
    session_id = world["ids"]["schedulable"]
    response = client.post(
        f"/sessions/{session_id}/meeting", headers=_auth(world["tokens"]["send_engine"])
    )
    assert response.status_code == 403


def test_a_fallback_stub_with_no_subject_or_times_is_409(world):
    session_id = world["ids"]["stub"]
    response = client.post(
        f"/sessions/{session_id}/meeting", headers=_auth(world["tokens"]["admin"])
    )
    assert response.status_code == 409


def test_graph_failure_is_502(world, monkeypatch):
    monkeypatch.setenv("GRAPH_ORGANISER_UPN", "organiser@example.com")
    monkeypatch.setenv("GRAPH_ORGANISER_ID", "11111111-2222-3333-4444-555555555555")

    def _boom(**kwargs):
        raise RuntimeError("Graph is down")

    monkeypatch.setattr(graph_meeting_service, "create_teams_meeting", _boom)

    session_id = world["ids"]["schedulable"]
    response = client.post(
        f"/sessions/{session_id}/meeting", headers=_auth(world["tokens"]["admin"])
    )
    assert response.status_code == 502


def test_creates_a_meeting_and_a_repeat_post_does_not_call_graph_again(
    world, monkeypatch
):
    monkeypatch.setenv("GRAPH_ORGANISER_UPN", "organiser@example.com")
    monkeypatch.setenv("GRAPH_ORGANISER_ID", "11111111-2222-3333-4444-555555555555")

    calls = []

    def _fake_create_teams_meeting(**kwargs):
        calls.append(kwargs)
        return FAKE_GRAPH_RESULT

    monkeypatch.setattr(
        graph_meeting_service, "create_teams_meeting", _fake_create_teams_meeting
    )

    session_id = world["ids"]["schedulable"]
    headers = _auth(world["tokens"]["admin"])

    first = client.post(f"/sessions/{session_id}/meeting", headers=headers)
    assert first.status_code == 201, first.text
    body = first.json()
    assert body["created"] is True
    assert body["graph_event_id"] == FAKE_GRAPH_RESULT["graph_event_id"]
    assert body["graph_join_url"] == FAKE_GRAPH_RESULT["graph_join_url"]
    assert len(calls) == 1

    second = client.post(f"/sessions/{session_id}/meeting", headers=headers)
    assert second.status_code == 200, second.text
    assert second.json()["created"] is False
    assert second.json()["graph_event_id"] == FAKE_GRAPH_RESULT["graph_event_id"]
    # The idempotency guard (item C): no second Graph call.
    assert len(calls) == 1

    db_session = get_session()
    row = db_session.execute(
        select(ScheduledSession).where(ScheduledSession.id == session_id)
    ).scalar_one()
    assert row.graph_event_id == FAKE_GRAPH_RESULT["graph_event_id"]
    assert row.graph_online_meeting_id == FAKE_GRAPH_RESULT["graph_online_meeting_id"]
    db_session.close()
