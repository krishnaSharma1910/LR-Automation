"""
=========================================================
Learning Report Automation

Module:
    test_reporting_cycle_snapshot_routes.py

Purpose:
    API-level tests for the roster-snapshot reset/replace routes
    (POST /reporting-cycles/{id}/reset-snapshot,
    /capture-replacement-snapshot, GET /snapshot-events), run
    against the REAL production database - same convention
    tests/test_api.py already uses (real throwaway data, cleaned
    up after), since these routes only exist on the production
    /reporting-cycles router. Business-logic edge cases (the full
    state machine, concurrency, historical integrity) are already
    covered against the sandbox in tests/test_snapshot_lifecycle.py;
    this file only proves the HTTP layer wires it up correctly -
    auth enforcement, request validation, status codes.

Usage:
    pytest tests/test_reporting_cycle_snapshot_routes.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import pytest
from fastapi.testclient import TestClient

from lr.api.app import app
from lr.db import user_admin, write_path
from lr.db.models import (
    ReportingCycle,
    ReportingCycleParticipant,
    ReportingCycleSnapshotEvent,
    User,
)
from lr.db.roster_snapshot import capture_snapshot
from lr.db.session import get_session

client = TestClient(app)

TEST_USER_EMAIL = "pytest.snapshot.routes@nasscomfoundation.org"
TEST_USER_PASSWORD = "PytestSnapshotRoutesOnly123!"


@pytest.fixture(scope="module", autouse=True)
def _authenticated_client():

    session = get_session()
    user_admin.create_user(session, TEST_USER_EMAIL, TEST_USER_PASSWORD)
    session.close()

    response = client.post(
        "/auth/login",
        json={"email": TEST_USER_EMAIL, "password": TEST_USER_PASSWORD},
    )
    assert response.status_code == 200, response.text

    client.headers.update(
        {"Authorization": f"Bearer {response.json()['access_token']}"}
    )

    # Removed again - these tests run against a real database, so an
    # account left behind becomes a real row on the Accounts page.
    yield

    session = get_session()
    session.query(User).filter_by(email=TEST_USER_EMAIL).delete()
    session.commit()
    session.close()


@pytest.fixture
def frozen_cycle():
    """A real, throwaway cycle with a real, throwaway captured
    snapshot - a single existing active participant is used so
    capture_snapshot() has something to actually put in it."""

    session = get_session()

    cycle, _ = write_path.get_or_create_reporting_cycle(
        session, cohort="PytestSnap", phase="1", month="Pytest", year="2099"
    )
    capture_snapshot(session, cycle.id)
    cycle_id = cycle.id
    session.close()

    yield cycle_id

    session = get_session()
    session.query(ReportingCycleSnapshotEvent).filter_by(
        reporting_cycle_id=cycle_id
    ).delete()
    session.query(ReportingCycleParticipant).filter_by(
        reporting_cycle_id=cycle_id
    ).delete()
    session.query(ReportingCycle).filter_by(id=cycle_id).delete()
    session.commit()
    session.close()


def test_reset_requires_authentication():
    unauthenticated = TestClient(app)
    response = unauthenticated.post(
        "/reporting-cycles/1/reset-snapshot", json={"reason": "x"}
    )
    assert response.status_code == 401


def test_reset_requires_a_reason(frozen_cycle):
    response = client.post(
        f"/reporting-cycles/{frozen_cycle}/reset-snapshot", json={"reason": ""}
    )
    assert response.status_code == 422


def test_reset_then_capture_replacement_full_flow(frozen_cycle):

    before = client.get(f"/reporting-cycles/{frozen_cycle}")
    assert before.status_code == 200
    assert before.json()["snapshot_status"] == "frozen"
    assert before.json()["snapshot_version"] == 1

    reset = client.post(
        f"/reporting-cycles/{frozen_cycle}/reset-snapshot",
        json={"reason": "roster was captured too early"},
    )
    assert reset.status_code == 204, reset.text

    after_reset = client.get(f"/reporting-cycles/{frozen_cycle}")
    assert after_reset.json()["snapshot_status"] == "invalidated"

    # A second reset is a conflict, not a silent success.
    duplicate = client.post(
        f"/reporting-cycles/{frozen_cycle}/reset-snapshot",
        json={"reason": "again"},
    )
    assert duplicate.status_code == 409

    events = client.get(f"/reporting-cycles/{frozen_cycle}/snapshot-events")
    assert events.status_code == 200
    event_types = [e["event_type"] for e in events.json()]
    assert event_types == ["reset", "captured"]  # newest first
    assert events.json()[0]["reason"] == "roster was captured too early"
    assert events.json()[0]["actor"] == TEST_USER_EMAIL

    replace = client.post(
        f"/reporting-cycles/{frozen_cycle}/capture-replacement-snapshot"
    )
    assert replace.status_code == 200, replace.text
    assert replace.json()["snapshot_version"] == 2

    after_replace = client.get(f"/reporting-cycles/{frozen_cycle}")
    assert after_replace.json()["snapshot_status"] == "frozen"
    assert after_replace.json()["snapshot_version"] == 2

    # Replacement without a prior reset is now also a conflict.
    duplicate_replace = client.post(
        f"/reporting-cycles/{frozen_cycle}/capture-replacement-snapshot"
    )
    assert duplicate_replace.status_code == 409


def test_reset_on_cycle_with_no_snapshot_is_a_conflict():

    session = get_session()
    cycle, _ = write_path.get_or_create_reporting_cycle(
        session, cohort="PytestSnapNone", phase="1", month="Pytest", year="2099"
    )
    cycle_id = cycle.id
    session.close()

    try:
        response = client.post(
            f"/reporting-cycles/{cycle_id}/reset-snapshot",
            json={"reason": "x"},
        )
        assert response.status_code == 409
    finally:
        session = get_session()
        session.query(ReportingCycle).filter_by(id=cycle_id).delete()
        session.commit()
        session.close()


def test_reset_unknown_cycle_404():
    response = client.post(
        "/reporting-cycles/999999999/reset-snapshot", json={"reason": "x"}
    )
    assert response.status_code == 404


def test_reset_identifies_the_correct_cycle_only(frozen_cycle):
    """Resetting one cycle must never affect a different one."""

    session = get_session()
    other_cycle, _ = write_path.get_or_create_reporting_cycle(
        session, cohort="PytestSnapOther", phase="1", month="Pytest", year="2099"
    )
    capture_snapshot(session, other_cycle.id)
    other_id = other_cycle.id
    session.close()

    try:
        client.post(
            f"/reporting-cycles/{frozen_cycle}/reset-snapshot",
            json={"reason": "only this one"},
        )

        untouched = client.get(f"/reporting-cycles/{other_id}")
        assert untouched.json()["snapshot_status"] == "frozen"
    finally:
        session = get_session()
        session.query(ReportingCycleSnapshotEvent).filter_by(
            reporting_cycle_id=other_id
        ).delete()
        session.query(ReportingCycleParticipant).filter_by(
            reporting_cycle_id=other_id
        ).delete()
        session.query(ReportingCycle).filter_by(id=other_id).delete()
        session.commit()
        session.close()
