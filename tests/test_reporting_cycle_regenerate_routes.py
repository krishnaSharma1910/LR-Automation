"""
=========================================================
Learning Report Automation

Module:
    test_reporting_cycle_regenerate_routes.py

Purpose:
    API-level tests for POST /reporting-cycles/{id}/regenerate -
    the production wiring of lr/exporters/snapshot_report.py's
    regenerate_cycle(), added so a captured replacement snapshot
    (see test_reporting_cycle_snapshot_routes.py) can actually
    produce a corrected Excel deliverable, not just a corrected
    database record. Same convention as that file: real
    production database, real throwaway cycles, cleaned up after.

    regenerate_cycle() itself - the multi-version correctness, the
    invalidated-cycle refusal, and the "never uses the live
    roster" proof - is already covered against the sandbox in
    tests/test_snapshot_report.py. This file only proves the HTTP
    layer: auth enforcement, status-code mapping, and that the
    route actually calls through to a real file getting rebuilt on
    disk.

Usage:
    pytest tests/test_reporting_cycle_regenerate_routes.py -v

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
from lr.db.roster_snapshot import capture_snapshot, reset_snapshot
from lr.db.session import get_session

client = TestClient(app)

TEST_USER_EMAIL = "pytest.regenerate.routes@nasscomfoundation.org"
TEST_USER_PASSWORD = "PytestRegenerateRoutesOnly123!"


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


def _delete_cycle(cycle_id: int) -> None:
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


@pytest.fixture
def generated_frozen_cycle():
    """
    A real, throwaway cycle with a real captured snapshot AND a
    throwaway output_filename already set - i.e. it's already been
    "generated" once, which is Regenerate's precondition. No file
    needs to exist at that path beforehand: regenerate_cycle()
    always writes a fresh copy from the slim template.
    """

    from config.settings import OUTPUT_DIR

    (OUTPUT_DIR / "pytest").mkdir(parents=True, exist_ok=True)

    session = get_session()

    cycle, _ = write_path.get_or_create_reporting_cycle(
        session, cohort="PytestRegen", phase="1", month="Pytest", year="2099"
    )
    capture_snapshot(session, cycle.id)
    write_path.set_reporting_cycle_output_filename(
        session, cycle, "pytest/PytestRegenerateRoutes.xlsx"
    )
    cycle_id = cycle.id
    session.close()

    yield cycle_id

    _delete_cycle(cycle_id)

    from config.settings import OUTPUT_DIR

    output_path = OUTPUT_DIR / "pytest" / "PytestRegenerateRoutes.xlsx"
    if output_path.exists():
        output_path.unlink()


def test_regenerate_requires_authentication():
    unauthenticated = TestClient(app)
    response = unauthenticated.post("/reporting-cycles/1/regenerate")
    assert response.status_code == 401


def test_regenerate_unknown_cycle_404():
    response = client.post("/reporting-cycles/999999999/regenerate")
    assert response.status_code == 404


def test_regenerate_a_cycle_never_generated_is_a_conflict():

    session = get_session()
    cycle, _ = write_path.get_or_create_reporting_cycle(
        session, cohort="PytestRegenNone", phase="1", month="Pytest", year="2099"
    )
    capture_snapshot(session, cycle.id)
    cycle_id = cycle.id
    session.close()

    try:
        response = client.post(f"/reporting-cycles/{cycle_id}/regenerate")
        assert response.status_code == 409
    finally:
        _delete_cycle(cycle_id)


def test_regenerate_an_invalidated_cycle_is_a_conflict(generated_frozen_cycle):

    session = get_session()
    reset_snapshot(
        session, generated_frozen_cycle, actor="pytest", reason="wrong roster"
    )
    session.close()

    response = client.post(f"/reporting-cycles/{generated_frozen_cycle}/regenerate")
    assert response.status_code == 409

    # No new snapshot version, no recapture, no live-roster
    # fallback - the cycle is still exactly as invalidated as the
    # reset above left it.
    after = client.get(f"/reporting-cycles/{generated_frozen_cycle}")
    assert after.json()["snapshot_status"] == "invalidated"
    assert after.json()["snapshot_version"] == 1


def test_regenerate_a_frozen_cycle_rebuilds_the_file(generated_frozen_cycle):

    from config.settings import OUTPUT_DIR

    response = client.post(f"/reporting-cycles/{generated_frozen_cycle}/regenerate")
    assert response.status_code == 200, response.text

    body = response.json()
    assert set(body) == {
        "snapshot_participants",
        "attendance_records_applied",
        "attendance_records_skipped",
        "worksheets_touched",
    }
    assert body["snapshot_participants"] > 0

    output_path = OUTPUT_DIR / "pytest" / "PytestRegenerateRoutes.xlsx"
    assert output_path.is_file()

    # Regeneration never changes the snapshot itself.
    after = client.get(f"/reporting-cycles/{generated_frozen_cycle}")
    assert after.json()["snapshot_status"] == "frozen"
    assert after.json()["snapshot_version"] == 1
