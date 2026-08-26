"""
=========================================================
Learning Report Automation

Module:
    test_beta_sandbox.py

Purpose:
    Proves the roster-snapshot sandbox is genuinely isolated
    (see ROSTER_SNAPSHOTS.md, Phase 0) - every /beta/... route
    reads/writes lr/db/sandbox_session.py's own SQLite file, and
    production data (queried via lr/db/session.py) is provably
    unchanged before and after exercising them. Reuses the same
    authenticated TestClient / login flow as tests/test_api.py.

Usage:
    pytest tests/test_beta_sandbox.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import pytest
from fastapi.testclient import TestClient

from lr.api.app import app
from lr.db.models import Company, Participant
from lr.db.sandbox_seed import seed_sandbox
from lr.db.sandbox_session import get_sandbox_session
from lr.db.session import get_session
from lr.db import user_admin

client = TestClient(app)

TEST_USER_EMAIL = "pytest.beta.tests@nasscomfoundation.org"
TEST_USER_PASSWORD = "PytestBetaTestingOnly123!"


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


def _production_snapshot():

    session = get_session()
    snapshot = (
        session.query(Participant).count(),
        session.query(Company).count(),
    )
    session.close()

    return snapshot


def test_beta_routes_are_isolated_from_production():

    before = _production_snapshot()

    seed_sandbox()

    sandbox_session = get_sandbox_session()
    seeded_participant = (
        sandbox_session.query(Participant)
        .filter_by(email="asha.menon@aon-seed.example")
        .one()
    )
    sandbox_session.close()

    # Read the seeded participant back through the API, proving
    # the /beta router is actually wired to the sandbox session.
    response = client.get(f"/beta/participants/{seeded_participant.id}")
    assert response.status_code == 200, response.text
    assert response.json()["email"] == "asha.menon@aon-seed.example"

    # The production /participants router must never see sandbox-only
    # data - proves the two engines don't leak into each other.
    response = client.get(
        "/participants", params={"search": "asha.menon@aon-seed.example"}
    )
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 0

    # Write through the beta router (deactivate a seeded participant).
    response = client.post(
        f"/beta/participants/{seeded_participant.id}/deactivate",
        params={"changed_by": "pytest-beta", "reason": "isolation test"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["is_active"] is False

    # Confirm the write landed in the sandbox, not production.
    sandbox_session = get_sandbox_session()
    refreshed = sandbox_session.get(Participant, seeded_participant.id)
    assert refreshed.is_active is False
    sandbox_session.close()

    after = _production_snapshot()
    assert after == before, (
        "Production participant/company counts changed after exercising "
        "/beta routes - sandbox isolation is broken"
    )
