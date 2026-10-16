"""
=========================================================
Learning Report Automation

Module:
    test_api.py

Purpose:
    API-level tests, run against whatever database
    DATABASE_URL (.env) currently points at - PostgreSQL once
    that's configured, per the explicit requirement not to only
    test against mocked SQLite. These tests are read-only
    against real data except where noted, so they're safe to
    run against the actual working database rather than a
    disposable fixture.

Usage:
    pytest tests/test_api.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import pytest
from fastapi.testclient import TestClient

from lr.api.app import app
from lr.db.session import get_session
from lr.db.models import (
    Participant,
    ParticipantAuditLog,
    UnmatchedAttendee,
    AttendanceRecord,
    ReconciliationMapping,
    BatchRun,
    BatchRunFile,
    ReportingCycle,
    User,
)
from lr.db import user_admin, write_path
from lr.api.schemas.reporting_cycle import ReportingCycleOut
from lr.api.services.file_processing_service import _reporting_cycles_touched

client = TestClient(app)

# A dedicated test account, not the real human login - created
# once per test session (idempotent: create_user() rejects an
# already-registered email, which is fine here, we just need it
# to exist) and used to authenticate every request below, proving
# the login flow itself works rather than bypassing it. Removed
# again afterwards: these tests run against a real database, so an
# account left behind shows up as a real row on the Accounts page
# and is indistinguishable there from a login someone meant to
# create.
TEST_USER_EMAIL = "pytest.tests@nasscomfoundation.org"
TEST_USER_PASSWORD = "PytestTestingOnly123!"

# lr/api/rate_limit.py locks out a client after 5 failed logins in
# 5 minutes. TestClient's requests all share one simulated client
# address, so every test in this file that deliberately fails a
# login shares that same budget - currently 3 across the whole
# suite. Keep that total under 5, or reset state via
# lr.api.rate_limit.clear_login_attempts() if a new test needs
# more room.


@pytest.fixture(scope="session", autouse=True)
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

    yield

    session = get_session()
    session.query(User).filter_by(email=TEST_USER_EMAIL).delete()
    session.commit()
    session.close()


@pytest.fixture
def test_participant():
    """
    Creates a real, throwaway participant via the API and
    deletes it (plus its audit log) afterward - these tests run
    against the actual working database, not a disposable
    fixture DB, so cleanup here isn't optional.
    """

    response = client.post(
        "/participants",
        json={
            "name": "Pytest Fixture Participant",
            "email": "pytest.fixture.participant@example-test.com",
            "company_id": 1,
            "changed_by": "pytest",
        },
    )
    assert response.status_code == 201
    participant = response.json()

    yield participant

    session = get_session()
    session.query(ParticipantAuditLog).filter_by(
        participant_id=participant["id"]
    ).delete()
    session.query(Participant).filter_by(id=participant["id"]).delete()
    session.commit()
    session.close()


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    # schema_version is None here because TestClient(app), used
    # without a `with` block, never runs the lifespan startup event -
    # see tests/test_schema_check.py for the check's own logic.
    assert "schema_version" in body


# ---------------------------------------------------------
# Auth
# ---------------------------------------------------------

def test_unauthenticated_request_rejected():
    anonymous = TestClient(app)  # no Authorization header
    response = anonymous.get("/participants")
    assert response.status_code == 401


def test_login_rejects_wrong_password():
    response = client.post(
        "/auth/login",
        json={"email": TEST_USER_EMAIL, "password": "definitely-wrong"},
    )
    assert response.status_code == 401


def test_login_rejects_non_nasscom_domain():
    # 400, not 401 - this is a request-format rejection, not a
    # credential failure, and it's fine to say so explicitly since
    # it's a fact about the input, not about whether any specific
    # account exists (see lr/api/routers/auth.py).
    response = client.post(
        "/auth/login",
        json={"email": "someone@gmail.com", "password": "whatever"},
    )
    assert response.status_code == 400


def test_login_unknown_and_wrong_password_give_identical_response():
    # Same status code AND same message either way - a login
    # form that distinguishes "no such account" from "wrong
    # password" leaks which emails are registered.
    wrong_password = client.post(
        "/auth/login",
        json={"email": TEST_USER_EMAIL, "password": "definitely-wrong"},
    )
    unknown_email = client.post(
        "/auth/login",
        json={
            "email": "no-such-account@nasscomfoundation.org",
            "password": "whatever",
        },
    )
    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()


def test_me_returns_current_user():
    response = client.get("/auth/me")
    assert response.status_code == 200
    assert response.json()["email"] == TEST_USER_EMAIL


# ---------------------------------------------------------
# Participants
# ---------------------------------------------------------

def test_list_participants():
    response = client.get("/participants?page=1&page_size=5")
    assert response.status_code == 200
    body = response.json()
    assert len(body["items"]) == 5
    assert body["total"] > 0


def test_get_participant():
    listed = client.get("/participants?page=1&page_size=1").json()["items"][0]
    response = client.get(f"/participants/{listed['id']}")
    assert response.status_code == 200
    assert response.json()["email"] == listed["email"]


def test_get_participant_not_found():
    response = client.get("/participants/999999999")
    assert response.status_code == 404


def test_participant_search_filters():
    response = client.get("/participants?search=zzz_no_such_person_zzz")
    assert response.status_code == 200
    assert response.json()["total"] == 0


def test_participant_attendance():
    listed = client.get("/participants?page=1&page_size=1").json()["items"][0]
    response = client.get(f"/participants/{listed['id']}/attendance")
    assert response.status_code == 200
    assert response.json()["total"] >= 0


def test_participant_company_filter():
    company_id = client.get("/participants?page=1&page_size=1").json()["items"][0]["company_id"]

    response = client.get(f"/participants?company_id={company_id}&page_size=100")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] > 0
    assert all(p["company_id"] == company_id for p in body["items"])


def test_participants_sorted_by_company_then_name():
    # No company filter - the full list should still be grouped by
    # company (then name within it), not just alphabetical by name,
    # so scanning the table reads as "one company at a time".
    items = client.get("/participants?page=1&page_size=100").json()["items"]
    company_names = [p["company_name"] for p in items]
    assert company_names == sorted(company_names)


# ---------------------------------------------------------
# Participant writes
# ---------------------------------------------------------

def test_create_participant_rejects_duplicate_email(test_participant):
    response = client.post(
        "/participants",
        json={
            "name": "Someone Else",
            "email": test_participant["email"],
            "company_id": 1,
            "changed_by": "pytest",
        },
    )
    assert response.status_code == 409


def test_create_participant_rejects_unknown_company():
    response = client.post(
        "/participants",
        json={
            "name": "Nobody",
            "email": "pytest.unknown.company@example-test.com",
            "company_id": 999999999,
            "changed_by": "pytest",
        },
    )
    assert response.status_code == 409


def test_update_participant_writes_audit_log(test_participant):
    response = client.patch(
        f"/participants/{test_participant['id']}",
        json={"name": "Renamed By Pytest", "changed_by": "pytest"},
    )
    assert response.status_code == 200
    assert response.json()["name"] == "Renamed By Pytest"

    audit = client.get(
        f"/participants/{test_participant['id']}/audit-log"
    ).json()
    fields_changed = {row["field"] for row in audit["items"]}
    assert "name" in fields_changed
    assert "created" in fields_changed


def test_update_participant_empty_body_rejected(test_participant):
    response = client.patch(
        f"/participants/{test_participant['id']}",
        json={"changed_by": "pytest"},
    )
    assert response.status_code == 400


def test_deactivate_and_reactivate_participant(test_participant):
    pid = test_participant["id"]

    deactivated = client.post(f"/participants/{pid}/deactivate")
    assert deactivated.status_code == 200
    assert deactivated.json()["is_active"] is False

    reactivated = client.post(f"/participants/{pid}/reactivate")
    assert reactivated.status_code == 200
    assert reactivated.json()["is_active"] is True


def test_deactivate_unknown_participant_404():
    response = client.post("/participants/999999999/deactivate")
    assert response.status_code == 404


# ---------------------------------------------------------
# Companies
# ---------------------------------------------------------

def test_list_companies():
    response = client.get("/companies")
    assert response.status_code == 200
    # 29 as of the WWRT Cohort 6 Aug'26 master refresh (Genzeon, IFI
    # Tech Solution, Invesco, Samsung India Electronics added).
    assert response.json()["total"] == 29


def test_companies_with_active_participants():
    everyone = client.get("/companies?page_size=100").json()
    active = client.get("/companies?page_size=100&with_active_participants=true").json()
    rest = client.get("/companies?page_size=100&with_active_participants=false").json()

    assert active["total"] + rest["total"] == everyone["total"]
    assert all(c["participant_count"] > c["spoc_count"] for c in active["items"])
    assert all(c["participant_count"] == c["spoc_count"] for c in rest["items"])


def test_get_company_not_found():
    assert client.get("/companies/999999999").status_code == 404


# ---------------------------------------------------------
# Technologies
# ---------------------------------------------------------

def test_list_technologies():
    response = client.get("/technologies")
    assert response.status_code == 200
    names = {t["name"] for t in response.json()}
    assert "PLS" in names
    assert "Role Model" in names
    pls = next(t for t in response.json() if t["name"] == "PLS")
    assert "Role Model" not in pls["aliases"]


# ---------------------------------------------------------
# Attendance
# ---------------------------------------------------------

def test_attendance_reported_minutes_respects_cap():
    """
    Confirms the API's reported_minutes is computed via
    CompanyReport.apply_cap(), not reimplemented - find any
    record where raw exceeds reported and check the technology's
    own max_minutes explains the difference exactly.
    """

    response = client.get("/attendance?page=1&page_size=100")
    assert response.status_code == 200

    capped = [
        row for row in response.json()["items"]
        if row["raw_minutes"] > row["reported_minutes"]
    ]

    for row in capped:
        technology = client.get(
            f"/technologies/{row['technology_id']}"
        ).json()
        assert row["reported_minutes"] == technology["max_minutes"]


def test_attendance_filter_by_status():
    response = client.get("/attendance?status=Ignored&page_size=5")
    assert response.status_code == 200
    for row in response.json()["items"]:
        assert row["status"] == "Ignored"


# ---------------------------------------------------------
# Reporting cycles
# ---------------------------------------------------------

def test_list_reporting_cycles():
    response = client.get("/reporting-cycles")
    assert response.status_code == 200
    months = {c["month"] for c in response.json()["items"]}
    assert {"June", "July", "August"} <= months


def test_reporting_cycles_are_listed_newest_month_first():
    # Sorting the month name as text gave August, July, June, October, September.
    import calendar

    number = {name.lower(): i for i, name in enumerate(calendar.month_name) if name}
    items = client.get("/reporting-cycles?page_size=100").json()["items"]
    keys = [(c["year"], number[c["month"].strip().lower()]) for c in items]

    assert keys == sorted(keys, reverse=True)


# ---------------------------------------------------------
# Reconciliation
# ---------------------------------------------------------

def test_list_reconciliation_mappings():
    response = client.get("/reconciliation/mappings")
    assert response.status_code == 200
    assert response.json()["total"] > 0


def test_approve_mapping_duplicate_conflicts():
    existing = client.get("/reconciliation/mappings?page_size=1").json()
    zoom_email = existing["items"][0]["source_email"]
    mapped_participant_id = existing["items"][0]["registered_participant_id"]

    # Needs a real, DIFFERENT participant to actually conflict -
    # a made-up id would 404 (unknown participant) instead of 409
    # (already mapped elsewhere), which isn't what this test is for.
    participants = client.get("/participants?page_size=5").json()["items"]
    other_participant_id = next(
        p["id"] for p in participants if p["id"] != mapped_participant_id
    )

    response = client.post(
        "/reconciliation/mappings/approve",
        json={
            "source_email": zoom_email,
            "registered_participant_id": other_participant_id,
            "approved_by": "pytest",
        },
    )
    assert response.status_code == 409


def test_approve_mapping_same_participant_is_idempotent():
    # Re-approving a zoom_email that's already mapped to the SAME
    # participant must succeed (200), not 409 - this is exactly
    # the case that used to fail with a stale "already mapped"
    # error whenever the review queue still showed an already-
    # approved row (see resolve_unmatched_for_email's docstring).
    existing = client.get("/reconciliation/mappings?page_size=1").json()
    zoom_email = existing["items"][0]["source_email"]
    mapped_participant_id = existing["items"][0]["registered_participant_id"]

    response = client.post(
        "/reconciliation/mappings/approve",
        json={
            "source_email": zoom_email,
            "registered_participant_id": mapped_participant_id,
            "approved_by": "pytest",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["registered_participant_id"] == mapped_participant_id

    # Re-approving the same (email, participant) pair a second
    # time right after must find nothing left to resolve, whatever
    # it resolved the first time around.
    second = client.post(
        "/reconciliation/mappings/approve",
        json={
            "source_email": zoom_email,
            "registered_participant_id": mapped_participant_id,
            "approved_by": "pytest",
        },
    )
    assert second.status_code == 200, second.text
    assert second.json()["resolved_unmatched_count"] == 0


def test_approve_mapping_unknown_participant():
    response = client.post(
        "/reconciliation/mappings/approve",
        json={
            "source_email": "definitely-not-mapped-yet@example.com",
            "registered_participant_id": 999999999,
            "approved_by": "pytest",
        },
    )
    assert response.status_code == 404


def test_reject_unmatched_not_found():
    response = client.post(
        "/reconciliation/pending/999999999/reject",
        json={"reviewed_by": "pytest"},
    )
    assert response.status_code == 404


@pytest.fixture
def test_unmatched_attendee(test_participant):
    """
    A throwaway UnmatchedAttendee row - reusing the first real
    Technology/ReportingCycle (read-only lookups) but a made-up
    zoom_email/participant pairing, so approving it can't collide
    with real reconciliation data. Cleans up the UnmatchedAttendee
    row, any AttendanceRecord/ReconciliationMapping the approval
    in the test created, and the row itself, afterward.
    """

    technology = client.get("/technologies").json()[0]
    cycle = client.get("/reporting-cycles?page_size=1").json()["items"][0]

    zoom_email = "pytest.zoom.unmatched@example-test.com"

    session = get_session()
    row = UnmatchedAttendee(
        reporting_cycle_id=cycle["id"],
        technology_id=technology["id"],
        raw_email=zoom_email,
        raw_name="Pytest Unmatched",
        attendance_minutes=42,
        classification="Needs Review",
        reason="pytest fixture",
    )
    session.add(row)
    session.commit()
    session.refresh(row)

    yield {
        "row_id": row.id,
        "zoom_email": zoom_email,
        "technology_id": technology["id"],
        "reporting_cycle_id": cycle["id"],
        "participant_id": test_participant["id"],
    }

    session.query(AttendanceRecord).filter_by(
        participant_id=test_participant["id"],
        technology_id=technology["id"],
        reporting_cycle_id=cycle["id"],
    ).delete()
    session.query(ReconciliationMapping).filter_by(
        source_email=zoom_email
    ).delete()
    session.query(UnmatchedAttendee).filter_by(id=row.id).delete()
    session.commit()
    session.close()


def test_approve_mapping_resolves_pending_row_and_writes_attendance(
    test_unmatched_attendee,
):
    fixture = test_unmatched_attendee

    pending_before = client.get(
        f"/reconciliation/pending?technology_id={fixture['technology_id']}"
        f"&reporting_cycle_id={fixture['reporting_cycle_id']}"
    ).json()["items"]
    assert any(row["raw_email"] == fixture["zoom_email"] for row in pending_before)

    response = client.post(
        "/reconciliation/mappings/approve",
        json={
            "source_email": fixture["zoom_email"],
            "registered_participant_id": fixture["participant_id"],
            "approved_by": "pytest",
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["resolved_unmatched_count"] == 1

    pending_after = client.get(
        f"/reconciliation/pending?technology_id={fixture['technology_id']}"
        f"&reporting_cycle_id={fixture['reporting_cycle_id']}"
    ).json()["items"]
    assert not any(
        row["raw_email"] == fixture["zoom_email"] for row in pending_after
    )

    attendance = client.get(
        f"/attendance?participant_id={fixture['participant_id']}"
        f"&technology_id={fixture['technology_id']}"
        f"&reporting_cycle_id={fixture['reporting_cycle_id']}"
    ).json()["items"]
    assert len(attendance) == 1
    assert attendance[0]["raw_minutes"] == 42
    assert attendance[0]["status"] == "Present"

    # Resolved rows move to the "Approved" view (review_status=approved)
    # instead of just vanishing - see resolve_unmatched_for_email.
    approved = client.get(
        f"/reconciliation/pending?review_status=approved"
        f"&technology_id={fixture['technology_id']}"
        f"&reporting_cycle_id={fixture['reporting_cycle_id']}"
    ).json()["items"]
    approved_row = next(
        row for row in approved if row["raw_email"] == fixture["zoom_email"]
    )
    assert approved_row["resolved_participant_id"] == fixture["participant_id"]
    # PR #7 (F7): approved_by is always the signed-in user, never the
    # client-supplied "pytest" this request body still sends (and which
    # the route now silently ignores) - see schemas/reconciliation.py.
    assert approved_row["approved_by"] == TEST_USER_EMAIL
    assert approved_row["resolved_at"] is not None


def test_approving_a_second_email_adds_to_minutes_on_the_registered_email(
    test_unmatched_attendee,
):
    fixture = test_unmatched_attendee

    session = get_session()
    session.add(AttendanceRecord(
        participant_id=fixture["participant_id"],
        technology_id=fixture["technology_id"],
        reporting_cycle_id=fixture["reporting_cycle_id"],
        raw_minutes=30,
        status="Present",
    ))
    session.commit()
    session.close()

    response = client.post(
        "/reconciliation/mappings/approve",
        json={
            "source_email": fixture["zoom_email"],
            "registered_participant_id": fixture["participant_id"],
        },
    )
    assert response.status_code == 200, response.text

    attendance = client.get(
        f"/attendance?participant_id={fixture['participant_id']}"
        f"&technology_id={fixture['technology_id']}"
        f"&reporting_cycle_id={fixture['reporting_cycle_id']}"
    ).json()["items"]
    assert attendance[0]["raw_minutes"] == 72
    assert isinstance(response.json()["updated_reports"], list)


def test_reject_then_reset_unmatched_row(test_unmatched_attendee):
    fixture = test_unmatched_attendee
    row_id = fixture["row_id"]

    reject = client.post(
        f"/reconciliation/pending/{row_id}/reject",
        json={"reviewed_by": "pytest", "reason": "not a real attendee"},
    )
    assert reject.status_code == 200, reject.text
    assert reject.json()["review_status"] == "rejected"

    # Rejecting an already-rejected row is a conflict, not a
    # silent no-op - it must be reset first.
    reject_again = client.post(
        f"/reconciliation/pending/{row_id}/reject",
        json={"reviewed_by": "pytest"},
    )
    assert reject_again.status_code == 409

    rejected_view = client.get(
        f"/reconciliation/pending?review_status=rejected"
        f"&technology_id={fixture['technology_id']}"
        f"&reporting_cycle_id={fixture['reporting_cycle_id']}"
    ).json()["items"]
    assert any(row["raw_email"] == fixture["zoom_email"] for row in rejected_view)

    reset = client.post(
        f"/reconciliation/pending/{row_id}/reset",
        json={"reviewed_by": "pytest"},
    )
    assert reset.status_code == 200, reset.text
    assert reset.json()["review_status"] == "pending"
    assert reset.json()["warning"] is None  # no suggested participant, nothing to restore

    pending_view = client.get(
        f"/reconciliation/pending?technology_id={fixture['technology_id']}"
        f"&reporting_cycle_id={fixture['reporting_cycle_id']}"
    ).json()["items"]
    assert any(row["raw_email"] == fixture["zoom_email"] for row in pending_view)

    # Resetting an already-pending row is also a conflict.
    reset_again = client.post(
        f"/reconciliation/pending/{row_id}/reset",
        json={"reviewed_by": "pytest"},
    )
    assert reset_again.status_code == 409


def _suggest_with_record(fixture, minutes, status):
    session = get_session()
    session.get(UnmatchedAttendee, fixture["row_id"]).suggested_participant_id = fixture["participant_id"]
    session.add(AttendanceRecord(
        participant_id=fixture["participant_id"],
        technology_id=fixture["technology_id"],
        reporting_cycle_id=fixture["reporting_cycle_id"],
        raw_minutes=minutes,
        status=status,
    ))
    session.commit()
    session.close()


def _record_of(fixture):
    items = client.get(
        f"/attendance?participant_id={fixture['participant_id']}"
        f"&technology_id={fixture['technology_id']}"
        f"&reporting_cycle_id={fixture['reporting_cycle_id']}"
    ).json()["items"]
    return items[0]["raw_minutes"], items[0]["status"]


def test_rejecting_clears_the_review_it_caused_and_reset_restores_it(test_unmatched_attendee):
    # Pooja's September 2026 LMS cell stayed "Review" after the
    # organiser whose minutes caused it was rejected.
    fixture = test_unmatched_attendee
    _suggest_with_record(fixture, 0, "Review")

    reject = client.post(
        f"/reconciliation/pending/{fixture['row_id']}/reject", json={"reason": "organiser"}
    )
    assert reject.status_code == 200, reject.text
    assert _record_of(fixture) == (0, "Absent")
    # Lists the report file it patched, if the cycle has one, so the
    # app can offer it for download.
    assert isinstance(reject.json()["updated_reports"], list)

    reset = client.post(f"/reconciliation/pending/{fixture['row_id']}/reset", json={})
    assert reset.status_code == 200, reset.text
    assert _record_of(fixture) == (0, "Review")


def test_rejecting_never_touches_real_minutes(test_unmatched_attendee):
    fixture = test_unmatched_attendee
    _suggest_with_record(fixture, 45, "Present")

    reject = client.post(f"/reconciliation/pending/{fixture['row_id']}/reject", json={})
    assert reject.status_code == 200, reject.text
    assert _record_of(fixture) == (45, "Present")


def test_reset_approved_row_warns_about_side_effects(test_unmatched_attendee):
    fixture = test_unmatched_attendee
    row_id = fixture["row_id"]

    approve = client.post(
        "/reconciliation/mappings/approve",
        json={
            "source_email": fixture["zoom_email"],
            "registered_participant_id": fixture["participant_id"],
            "approved_by": "pytest",
        },
    )
    assert approve.status_code == 200, approve.text

    reset = client.post(
        f"/reconciliation/pending/{row_id}/reset",
        json={"reviewed_by": "pytest"},
    )
    assert reset.status_code == 200, reset.text
    assert reset.json()["review_status"] == "pending"
    assert reset.json()["warning"] is not None


# ---------------------------------------------------------
# Reconciliation review queue
# ---------------------------------------------------------

def test_list_pending():
    response = client.get("/reconciliation/pending?page_size=5")
    assert response.status_code == 200
    assert response.json()["total"] >= 0


def test_pending_filter_has_suggestion():
    response = client.get("/reconciliation/pending?has_suggestion=true")
    assert response.status_code == 200
    for row in response.json()["items"]:
        assert row["suggested_participant_id"] is not None


def test_pending_filter_classification():
    response = client.get("/reconciliation/pending?classification=Ignored")
    assert response.status_code == 200
    for row in response.json()["items"]:
        assert row["classification"] == "Ignored"


# ---------------------------------------------------------
# Report download
# ---------------------------------------------------------

def test_download_reporting_cycle():
    cycle = client.get("/reporting-cycles?page_size=1").json()["items"][0]
    response = client.get(f"/reporting-cycles/{cycle['id']}/download")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith(
        "application/vnd.openxmlformats"
    )
    assert len(response.content) > 0


def test_download_unknown_cycle_404():
    response = client.get("/reporting-cycles/999999999/download")
    assert response.status_code == 404


# ---------------------------------------------------------
# Multi-file batch upload
# ---------------------------------------------------------

def test_batch_upload_requires_files():
    response = client.post("/batch/files/process-batch", files=[])
    assert response.status_code in (400, 422)


def test_batch_upload_skips_unsupported_and_continues():
    files = [
        ("files", ("notes.txt", b"hello", "text/plain")),
    ]
    response = client.post("/batch/files/process-batch", files=files)
    assert response.status_code == 200
    body = response.json()
    assert body["results"][0]["status"] == "skipped"


def test_reporting_cycles_touched_matches_the_response_schema():
    """
    Regression test: _reporting_cycles_touched() used to hand-roll
    a plain id/cohort/phase/month/year/output_filename dict for
    each cycle a batch run touched - predating ReportingCycleOut
    gaining snapshot_status/snapshot_version/snapshot_
    participant_count, so a real successful batch upload raised
    ResponseValidationError (500) despite the files themselves
    having processed correctly. No existing batch test caught this
    because the only prior case exercised (an unsupported file
    type) never reaches a successful ReportingCycle at all, leaving
    _reporting_cycles_touched()'s list empty. This builds the
    minimal real BatchRun/BatchRunFile/ReportingCycle rows needed
    to exercise it directly, without needing a real Zoom/LMS file.
    """

    session = get_session()

    cycle, _ = write_path.get_or_create_reporting_cycle(
        session, cohort="PytestBatch", phase="1", month="Pytest", year="2099"
    )

    batch_run = BatchRun(folder_path="pytest-batch-schema-check", status="completed")
    session.add(batch_run)
    session.flush()

    session.add(
        BatchRunFile(
            batch_run_id=batch_run.id,
            file_name="pytest.csv",
            detected_type="zoom",
            status="success",
            reporting_cycle_id=cycle.id,
        )
    )
    session.commit()

    batch_run_id = batch_run.id
    cycle_id = cycle.id

    try:
        touched = _reporting_cycles_touched("pytest-batch-schema-check")

        assert len(touched) == 1
        # Must not raise - this is exactly what FastAPI's response
        # serialization does, and exactly what raised before the fix.
        ReportingCycleOut(**touched[0])
        assert touched[0]["id"] == cycle_id
        assert touched[0]["snapshot_status"] == "none"

    finally:
        session.query(BatchRunFile).filter_by(batch_run_id=batch_run_id).delete()
        session.query(BatchRun).filter_by(id=batch_run_id).delete()
        session.query(ReportingCycle).filter_by(id=cycle_id).delete()
        session.commit()
        session.close()


# ---------------------------------------------------------
# Batch history
# ---------------------------------------------------------

def test_list_batch_runs():
    response = client.get("/batch/runs")
    assert response.status_code == 200
    assert response.json()["total"] > 0


def test_get_batch_run_detail():
    listed = client.get("/batch/runs?page_size=1").json()["items"][0]
    response = client.get(f"/batch/runs/{listed['id']}")
    assert response.status_code == 200
    assert "files" in response.json()


def test_get_batch_run_not_found():
    assert client.get("/batch/runs/999999999").status_code == 404


def test_upload_rejects_unsupported_file_type():
    response = client.post(
        "/batch/files/process",
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert response.status_code == 400


# ---------------------------------------------------------
# Analytics
# ---------------------------------------------------------

def test_analytics_overview_shape():
    response = client.get("/analytics/overview")
    assert response.status_code == 200
    body = response.json()

    assert body["total_active_participants"] > 0
    assert isinstance(body["participants_by_company"], list)
    assert isinstance(body["minutes_by_technology"], list)
    assert isinstance(body["top_participants"], list)
    assert isinstance(body["engagement_by_cycle"], list)
    assert isinstance(body["attendance_status_breakdown"], list)

    # Company shares must actually cover every active,
    # non-SPOC participant - "Other" exists so nobody's silently
    # dropped just because their company isn't in the top N.
    assert (
        sum(row["count"] for row in body["participants_by_company"])
        == body["total_active_participants"]
    )


def test_analytics_excludes_lms_from_per_technology_breakdown():
    # LMS is a Technology row so the pipeline can write against
    # it, but it's self-paced portal time, not a taught session -
    # it must be reported on its own, never inside the
    # per-technology comparison. See PORTAL_TECHNOLOGY_NAME.
    body = client.get("/analytics/overview").json()

    names = [t["technology_name"] for t in body["minutes_by_technology"]]
    assert "LMS" not in names

    assert body["portal_total_minutes"] > 0
    assert body["session_total_minutes"] > 0

    # The per-technology rows must add up to the session total -
    # proves nothing else silently fell out alongside LMS.
    assert (
        sum(t["total_minutes"] for t in body["minutes_by_technology"])
        == body["session_total_minutes"]
    )


def test_analytics_engagement_by_company_ranking():
    body = client.get("/analytics/overview").json()
    rows = body["engagement_by_company"]

    assert rows, "expected at least one company with decided records"
    assert all(0 <= row["attendance_rate"] <= 100 for row in rows)

    # Small-sample companies must never outrank a large one on a
    # single lucky data point - they sort to the bottom whatever
    # their rate. See MIN_PARTICIPANTS_FOR_RANKING.
    flags = [row["is_small_sample"] for row in rows]
    assert flags == sorted(flags), "small-sample companies must sort last"

    ranked = [row for row in rows if not row["is_small_sample"]]
    rates = [row["attendance_rate"] for row in ranked]
    assert rates == sorted(rates, reverse=True)


def test_analytics_participation_bands_cover_every_participant():
    body = client.get("/analytics/overview").json()
    bands = body["participation_bands"]

    assert [b["label"] for b in bands] == [
        "None", "1-2", "3-4", "5-6", "7-8", "9+"
    ]
    # Bands must partition the roster exactly - nobody counted
    # twice, nobody dropped.
    assert sum(b["count"] for b in bands) == body["total_active_participants"]


def test_analytics_per_cycle_slices_sum_to_totals():
    # The cycle dropdowns filter client-side against these
    # pre-sliced maps, so they have to reconcile exactly with the
    # unfiltered totals - otherwise "All cycles" and the sum of
    # each individual cycle would quietly disagree.
    body = client.get("/analytics/overview").json()

    assert body["cycles"], "expected at least one reporting cycle"

    per_cycle_total = 0
    for cycle in body["cycles"]:
        rows = body["minutes_by_technology_by_cycle"][str(cycle["id"])]
        per_cycle_total += sum(r["total_minutes"] for r in rows)

    assert per_cycle_total == body["session_total_minutes"]

    # Every cycle must have a company slice too (possibly empty),
    # so the frontend never indexes a missing key.
    for cycle in body["cycles"]:
        assert str(cycle["id"]) in body["engagement_by_company_by_cycle"]


def test_analytics_attendance_rate_is_present_over_decided():
    body = client.get("/analytics/overview").json()

    counts = {row["status"]: row["count"] for row in body["attendance_status_breakdown"]}
    present = counts.get("Present", 0)
    decided = present + counts.get("Absent", 0)

    assert body["attendance_rate"] == round((present / decided) * 100)
    assert 0 <= body["attendance_rate"] <= 100


def test_analytics_overview_excludes_spocs():
    non_spoc_total = client.get(
        "/participants?is_active=true&is_spoc=false&page_size=1"
    ).json()["total"]

    body = client.get("/analytics/overview").json()

    assert body["total_active_participants"] == non_spoc_total


# ---------------------------------------------------------
# Input validation
# ---------------------------------------------------------

@pytest.mark.parametrize("query", ["page=0", "page_size=0", "page_size=101"])
def test_invalid_pagination_rejected(query):
    response = client.get(f"/participants?{query}")
    assert response.status_code == 422
