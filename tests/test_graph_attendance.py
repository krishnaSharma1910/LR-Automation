"""
=========================================================
Learning Report Automation

Module:
    test_graph_attendance.py

Purpose:
    Item D, built: POST /sessions/{id}/attendance/fetch and
    GET /sessions/{id}/attendance/reconciliation
    (lr/api/routers/graph_attendance.py) against a real database, with
    lr.graph.client's attendance calls monkeypatched so nothing here
    calls the real Graph API - that path is expected to fail live
    until IT grants the two outstanding permissions. Covers the
    404/409/502 mappings and that the stored raw response actually
    flows correctly through TeamsParser -> AttendanceMapper ->
    EmailReconciliation -> NameReconciliation (contract clause 13),
    not just that the pipeline runs without error.

Usage:
    pytest tests/test_graph_attendance.py -v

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
from lr.api.services import graph_attendance_service
from lr.db import user_admin
from lr.db.models import Company, GraphAttendanceRaw, Participant, ScheduledSession, User
from lr.db.repository import load_participants
from lr.db.session import get_session

client = TestClient(app)

PASSWORD = "PytestGraphAttendanceOnly123!"
ADMIN_EMAIL = "pytest.graphattendance.admin@nasscomfoundation.org"

EXTERNAL_REF_PREFIX = "f0000000-0000-4000-8000-00000000"
EMAIL_PREFIX = "pytest.graphattendance."
COMPANY_NAME = "Pytest Graph Attendance Company"

MATCHED_EMAIL = f"{EMAIL_PREFIX}matched@example-test.com"
NOSHOW_EMAIL = f"{EMAIL_PREFIX}noshow@example-test.com"
CROSSDOMAIN_REGISTERED_EMAIL = f"{EMAIL_PREFIX}crossdomain@example-test.com"
CROSSDOMAIN_TEAMS_EMAIL = f"{EMAIL_PREFIX}crossdomain@othercorp-test.com"
UNKNOWN_TEAMS_EMAIL = f"{EMAIL_PREFIX}zzqxv@othercorp-test.com"

FAKE_REPORT = {
    "id": "report-1",
    "attendanceRecords": [
        {
            "emailAddress": MATCHED_EMAIL,
            "identity": {"displayName": "Pytest Matched"},
            "totalAttendanceInSeconds": 1800,
            "attendanceIntervals": [],
        },
        {
            "emailAddress": CROSSDOMAIN_TEAMS_EMAIL,
            "identity": {"displayName": "Pytest CrossDomain"},
            "totalAttendanceInSeconds": 900,
            "attendanceIntervals": [],
        },
        {
            "emailAddress": UNKNOWN_TEAMS_EMAIL,
            "identity": {"displayName": "Zzqxvthisisnotarealname Wobblefrog"},
            "totalAttendanceInSeconds": 300,
            "attendanceIntervals": [],
        },
    ],
}


def _cleanup() -> None:
    session = get_session()
    participant_ids = select(Participant.id).where(
        Participant.email.like(f"{EMAIL_PREFIX}%")
    )
    session.query(GraphAttendanceRaw).filter(
        GraphAttendanceRaw.scheduled_session_id.in_(
            select(ScheduledSession.id).where(
                ScheduledSession.external_ref.like(f"{EXTERNAL_REF_PREFIX}%")
            )
        )
    ).delete(synchronize_session=False)
    session.query(ScheduledSession).filter(
        ScheduledSession.external_ref.like(f"{EXTERNAL_REF_PREFIX}%")
    ).delete(synchronize_session=False)
    session.query(Participant).filter(
        Participant.email.like(f"{EMAIL_PREFIX}%")
    ).delete(synchronize_session=False)
    session.query(Company).filter_by(name=COMPANY_NAME).delete()
    session.query(User).filter_by(email=ADMIN_EMAIL).delete()
    session.commit()
    session.close()


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def world():
    _cleanup()

    try:
        session = get_session()

        company = Company(name=COMPANY_NAME, worksheet_name="Pytest Graph Attendance")
        session.add(company)
        session.flush()

        def person(email, name):
            p = Participant(company_id=company.id, name=name, email=email, is_active=True)
            session.add(p)
            return p

        person(MATCHED_EMAIL, "Pytest Matched")
        person(NOSHOW_EMAIL, "Pytest NoShow")
        person(CROSSDOMAIN_REGISTERED_EMAIL, "Pytest CrossDomain")

        no_meeting = ScheduledSession(
            external_system="dataverse",
            external_ref=f"{EXTERNAL_REF_PREFIX}0001",
            subject="No Meeting Yet",
            webinar_title="No Meeting Yet",
            starts_at=datetime(2026, 9, 10, 9, 30, tzinfo=timezone.utc),
            ends_at=datetime(2026, 9, 10, 10, 30, tzinfo=timezone.utc),
        )
        with_meeting = ScheduledSession(
            external_system="dataverse",
            external_ref=f"{EXTERNAL_REF_PREFIX}0002",
            subject="Has A Meeting",
            webinar_title="Has A Meeting",
            starts_at=datetime(2026, 9, 10, 9, 30, tzinfo=timezone.utc),
            ends_at=datetime(2026, 9, 10, 10, 30, tzinfo=timezone.utc),
            graph_event_id="event-fixture-1",
            graph_online_meeting_id="online-meeting-fixture-1",
            graph_join_url="https://teams.microsoft.com/l/meetup/fixture",
            graph_ical_uid="ical-fixture-1",
        )
        session.add_all([no_meeting, with_meeting])
        session.commit()

        ids = {"no_meeting": no_meeting.id, "with_meeting": with_meeting.id}
        session.close()

        _, error = user_admin.create_user(get_session(), ADMIN_EMAIL, PASSWORD, role="admin")
        assert error is None, error

        response = client.post(
            "/auth/login", json={"email": ADMIN_EMAIL, "password": PASSWORD}
        )
        assert response.status_code == 200, response.text
        token = response.json()["access_token"]

        yield {"ids": ids, "token": token}

    finally:
        _cleanup()


def test_fetch_unknown_session_is_404(world):
    response = client.post(
        "/sessions/999999999/attendance/fetch", headers=_auth(world["token"])
    )
    assert response.status_code == 404


def test_fetch_without_a_meeting_yet_is_409(world):
    session_id = world["ids"]["no_meeting"]
    response = client.post(
        f"/sessions/{session_id}/attendance/fetch", headers=_auth(world["token"])
    )
    assert response.status_code == 409


def test_reconciliation_before_any_fetch_is_409(world):
    session_id = world["ids"]["with_meeting"]
    response = client.get(
        f"/sessions/{session_id}/attendance/reconciliation", headers=_auth(world["token"])
    )
    assert response.status_code == 409


def test_graph_failure_on_fetch_is_502(world, monkeypatch):
    def _boom(organiser_id, online_meeting_id):
        raise RuntimeError("Graph is down")

    monkeypatch.setenv("GRAPH_ORGANISER_ID", "11111111-2222-3333-4444-555555555555")
    monkeypatch.setattr(graph_attendance_service, "list_attendance_reports", _boom)

    session_id = world["ids"]["with_meeting"]
    response = client.post(
        f"/sessions/{session_id}/attendance/fetch", headers=_auth(world["token"])
    )
    assert response.status_code == 502


def test_fetch_stores_raw_response_then_reconciliation_runs_the_ladder(
    world, monkeypatch
):
    monkeypatch.setenv("GRAPH_ORGANISER_ID", "11111111-2222-3333-4444-555555555555")
    monkeypatch.setattr(
        graph_attendance_service, "list_attendance_reports",
        lambda organiser_id, online_meeting_id: [{"id": "report-1"}],
    )
    monkeypatch.setattr(
        graph_attendance_service, "get_attendance_report",
        lambda organiser_id, online_meeting_id, report_id: FAKE_REPORT,
    )

    session_id = world["ids"]["with_meeting"]
    headers = _auth(world["token"])

    fetch_response = client.post(
        f"/sessions/{session_id}/attendance/fetch", headers=headers
    )
    assert fetch_response.status_code == 200, fetch_response.text
    assert fetch_response.json() == {
        "session_id": session_id,
        "reports_fetched": 1,
        "report_ids": ["report-1"],
    }

    db_session = get_session()
    stored = db_session.execute(
        select(GraphAttendanceRaw).where(
            GraphAttendanceRaw.scheduled_session_id == session_id
        )
    ).scalars().all()
    assert len(stored) == 1
    assert stored[0].raw_response == FAKE_REPORT
    participant_df, _ = load_participants(db_session)
    db_session.close()

    reconciliation_response = client.get(
        f"/sessions/{session_id}/attendance/reconciliation", headers=headers
    )
    assert reconciliation_response.status_code == 200, reconciliation_response.text
    body = reconciliation_response.json()

    assert body["reports_used"] == ["report-1"]
    assert body["raw_records"] == 3
    assert body["unique_participants"] == 3
    # Only the "Matched" participant's own email is in the fake Teams
    # response - deterministic regardless of how many other real
    # participants exist in this database.
    assert body["matched_participants"] == 1
    assert body["registered_participants"] == len(participant_df)
    assert body["absent_participants"] == len(participant_df) - 1
    # CrossDomain's Teams email and the deliberately-nonsense email
    # are both absent from participant_df by construction.
    assert body["unregistered_attendees"] == 2
    assert body["ignored_unregistered"] == 0
    # CrossDomain: same username, different domain from its
    # registered email - EmailReconciliation's exact target case.
    assert body["email_match_suggestions"] == 1
    assert body["still_unmatched_after_email"] == 1
    # Whether the nonsense name/email ends up as a fuzzy suggestion or
    # stays unmatched depends on what else is in this shared database
    # (NameReconciliation compares against every registered
    # participant, not just this test's fixtures) - only the total is
    # deterministic here.
    assert body["name_match_suggestions"] + body["still_unmatched_after_name"] == 1
