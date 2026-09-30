"""
=========================================================
Learning Report Automation

Module:
    test_auth_hardening.py

Purpose:
    F6, F7 and F18 in REVIEW_2026-09.md.

    F6 - the /auth/login rate limit keys on the real client
    behind a trusted proxy (LOGIN_RATE_LIMIT_TRUSTED_PROXIES),
    a spoofed X-Forwarded-For never moves a client to a fresh
    bucket, the header is ignored entirely when the setting is
    unset, and stale entries are dropped.

    F7 - the audit "who" (participant audit log changed_by,
    reconciliation approved_by / reviewed_by) is the signed-in
    user, whatever the request body or query string claims.

    F18 - login runs bcrypt whether or not the account exists
    (no timing oracle), and a password over bcrypt's 72-byte
    limit is a 400, not a 500.

    Also pins the Power Automate send flow's login: POST
    /auth/login's request and response are unchanged, and its
    normal login is never rate-limited.

    Every account, email and address here is synthetic
    (documentation ranges 192.0.2.0/24, 198.51.100.0/24,
    203.0.113.0/24 for public clients; 10.0.0.0/8 for the proxy).

Usage:
    pytest tests/test_auth_hardening.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from lr.api import rate_limit
from lr.api.app import app
from lr.api.auth import roles_for
from lr.db import user_admin
from lr.db.models import (
    Company,
    Participant,
    ParticipantAuditLog,
    ReconciliationMapping,
    ReportingCycle,
    Technology,
    UnmatchedAttendee,
    User,
)
from lr.db.session import get_session

TRUSTED_ENV = "LOGIN_RATE_LIMIT_TRUSTED_PROXIES"

ADMIN_EMAIL = "pytest.auth.admin@nasscomfoundation.org"
SUPER_EMAIL = "pytest.auth.super@nasscomfoundation.org"
FLOW_EMAIL = "pytest.auth.flow@nasscomfoundation.org"
INACTIVE_EMAIL = "pytest.auth.inactive@nasscomfoundation.org"
PASSWORD = "PytestAuthHardening123!"

UNKNOWN_EMAIL = "pytest.auth.nobody@nasscomfoundation.org"

PROXY = "10.20.30.40"
PARTICIPANT_PREFIX = "pytest.f7."
CYCLE_COHORT = "pytest-f7"
SPOOFED_NAME = "somebody.else@example-test.com"

ACCOUNTS = [
    (ADMIN_EMAIL, "admin"),
    (SUPER_EMAIL, "super_admin"),
    (FLOW_EMAIL, "send_engine"),
    (INACTIVE_EMAIL, "admin"),
]


def _reset_limiter():
    rate_limit._attempts.clear()
    if hasattr(rate_limit, "_last_sweep"):
        rate_limit._last_sweep = 0.0


def _delete_accounts(session):
    session.query(User).filter(
        User.email.in_([email for email, _ in ACCOUNTS])
    ).delete(synchronize_session=False)
    session.commit()


@pytest.fixture(scope="module", autouse=True)
def _accounts():

    session = get_session()
    _delete_accounts(session)

    for email, role in ACCOUNTS:
        user, error = user_admin.create_user(session, email, PASSWORD, role=role)
        assert error is None, error

    inactive = session.execute(select(User).where(User.email == INACTIVE_EMAIL)).scalar_one()
    inactive.is_active = False
    session.commit()
    session.close()

    yield

    session = get_session()
    _delete_accounts(session)
    session.close()


@pytest.fixture(autouse=True)
def _clean_limiter(monkeypatch):
    monkeypatch.delenv(TRUSTED_ENV, raising=False)
    _reset_limiter()
    yield
    _reset_limiter()


def _client(peer=PROXY):
    return TestClient(app, client=(peer, 50000))


def _login(client, email, password, forwarded_for=None):
    headers = {"X-Forwarded-For": forwarded_for} if forwarded_for else {}
    return client.post("/auth/login", json={"email": email, "password": password}, headers=headers)


def _fail(client, forwarded_for=None):
    return _login(client, UNKNOWN_EMAIL, "wrong-password", forwarded_for)


def _token_client(email):
    client = _client("192.0.2.200")
    response = _login(client, email, PASSWORD)
    assert response.status_code == 200, response.text
    client.headers.update({"Authorization": f"Bearer {response.json()['access_token']}"})
    return client


# =========================================================
# F6 - which client the login rate limit counts
# =========================================================

def test_clients_behind_the_trusted_proxy_get_separate_buckets(monkeypatch):
    """The bug: behind Render's proxy every request came from the
    proxy's address, so five failures by one person locked every
    other user out too."""

    monkeypatch.setenv(TRUSTED_ENV, "10.0.0.0/8")
    proxy = _client()

    for _ in range(rate_limit.MAX_ATTEMPTS):
        assert _fail(proxy, "203.0.113.5").status_code == 401

    assert _fail(proxy, "203.0.113.5").status_code == 429

    # A different person behind the same proxy is unaffected.
    assert _fail(proxy, "198.51.100.7").status_code == 401


def test_a_spoofed_x_forwarded_for_cannot_dodge_the_limit(monkeypatch):
    """The attacker controls everything to the LEFT of the address
    the trusted proxy appends. Rotating a fake entry on every
    attempt must not buy a fresh bucket."""

    monkeypatch.setenv(TRUSTED_ENV, "10.0.0.0/8")
    proxy = _client()

    for i in range(rate_limit.MAX_ATTEMPTS):
        spoofed = f"192.0.2.{i + 1}, 203.0.113.5"
        assert _fail(proxy, spoofed).status_code == 401

    assert _fail(proxy, "192.0.2.99, 203.0.113.5").status_code == 429
    # ...and claiming to BE a trusted proxy doesn't help either.
    assert _fail(proxy, "203.0.113.5, 10.9.9.9").status_code == 429

    # The attacker locked out only themselves: an honest client
    # behind the same proxy - including one whose real address the
    # attacker wrote into their spoofed entries - still gets in.
    assert _fail(proxy, "198.51.100.7").status_code == 401
    assert _fail(proxy, "192.0.2.1").status_code == 401


def test_the_header_is_ignored_from_a_client_that_is_not_a_trusted_proxy(monkeypatch):
    """A client connecting directly (not via the trusted proxy)
    can't choose its bucket with the header."""

    monkeypatch.setenv(TRUSTED_ENV, "10.0.0.0/8")
    direct = _client("198.51.100.50")

    for i in range(rate_limit.MAX_ATTEMPTS):
        assert _fail(direct, f"192.0.2.{i + 1}").status_code == 401

    assert _fail(direct, "192.0.2.77").status_code == 429


def test_with_no_trusted_proxy_configured_the_header_is_never_read():
    """The state before the Render setting is made: keyed on the
    connecting address exactly as before - no weaker, and not
    spoofable."""

    proxy = _client()

    for i in range(rate_limit.MAX_ATTEMPTS):
        assert _fail(proxy, f"192.0.2.{i + 1}").status_code == 401

    assert _fail(proxy, "192.0.2.88").status_code == 429


@pytest.mark.parametrize("setting", ["not-an-ip, 10.0.0.0/8", " 10.0.0.0/8 ,,", "10.20.30.40"])
def test_a_messy_setting_does_not_break_login(monkeypatch, setting):

    monkeypatch.setenv(TRUSTED_ENV, setting)
    proxy = _client()

    for _ in range(rate_limit.MAX_ATTEMPTS):
        assert _fail(proxy, "203.0.113.5").status_code == 401

    assert _fail(proxy, "203.0.113.5").status_code == 429
    assert _fail(proxy, "198.51.100.7").status_code == 401


@pytest.mark.parametrize("header", ["", "garbage", "203.0.113.5, not-an-ip", ", ,"])
def test_a_malformed_header_falls_back_to_the_connecting_address(monkeypatch, header):
    """Never raises, and never lets a broken header create a new
    bucket - it counts against the proxy's own address."""

    monkeypatch.setenv(TRUSTED_ENV, "10.0.0.0/8")
    proxy = _client()

    assert _fail(proxy, header or None).status_code == 401
    assert list(rate_limit._attempts) == [PROXY]


def test_old_entries_are_dropped_not_kept_forever(monkeypatch):
    """_attempts used to keep every key that stayed under the
    limit for the life of the process."""

    # The limiter's own clock only - patching time.monotonic itself
    # would freeze the event loop's clock too.
    now = [1_000_000.0]
    monkeypatch.setattr(rate_limit, "_now", lambda: now[0], raising=False)
    monkeypatch.setenv(TRUSTED_ENV, "10.0.0.0/8")
    proxy = _client()

    for i in range(20):
        assert _fail(proxy, f"203.0.113.{i + 1}").status_code == 401

    assert len(rate_limit._attempts) == 20

    now[0] += rate_limit.WINDOW_SECONDS + 1
    assert _fail(proxy, "198.51.100.1").status_code == 401

    assert list(rate_limit._attempts) == ["198.51.100.1"]


def test_the_table_is_capped(monkeypatch):

    monkeypatch.setattr(rate_limit, "MAX_TRACKED_CLIENTS", 5)
    monkeypatch.setenv(TRUSTED_ENV, "10.0.0.0/8")
    proxy = _client()

    for i in range(8):
        _fail(proxy, f"203.0.113.{i + 1}")

    assert len(rate_limit._attempts) == 5
    assert "203.0.113.8" in rate_limit._attempts
    assert "203.0.113.1" not in rate_limit._attempts


# =========================================================
# The Power Automate send flow's login
# =========================================================

def test_the_flow_login_request_and_response_are_unchanged():

    response = _login(_client(), FLOW_EMAIL, PASSWORD)

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"access_token", "token_type", "email", "roles"}
    assert body["token_type"] == "bearer"
    assert body["email"] == FLOW_EMAIL
    assert body["roles"] == sorted(roles_for("send_engine"))


@pytest.mark.parametrize("trusted", [None, "10.0.0.0/8"])
def test_successful_logins_are_never_rate_limited(monkeypatch, trusted):
    """One login per campaign run - many runs in a row still never
    hit the limit, because only failures count."""

    if trusted:
        monkeypatch.setenv(TRUSTED_ENV, trusted)

    proxy = _client()

    for _ in range(rate_limit.MAX_ATTEMPTS * 3):
        assert _login(proxy, FLOW_EMAIL, PASSWORD, "40.74.0.10").status_code == 200


def test_other_clients_failures_do_not_block_the_flow(monkeypatch):
    """With the proxy trusted, someone else's failed logins
    through Render's proxy no longer lock the flow out."""

    monkeypatch.setenv(TRUSTED_ENV, "10.0.0.0/8")
    proxy = _client()

    for _ in range(rate_limit.MAX_ATTEMPTS):
        _fail(proxy, "203.0.113.5")

    assert _login(proxy, FLOW_EMAIL, PASSWORD, "40.74.0.10").status_code == 200


# =========================================================
# F18 - login timing, and the 72-byte bcrypt limit
# =========================================================

@pytest.fixture
def bcrypt_calls(monkeypatch):

    calls = []
    real = user_admin.verify_password

    def counting(password, password_hash):
        calls.append(password_hash)
        return real(password, password_hash)

    monkeypatch.setattr(user_admin, "verify_password", counting)
    return calls


def test_an_unknown_email_still_runs_bcrypt(bcrypt_calls):

    session = get_session()
    try:
        assert user_admin.authenticate(session, UNKNOWN_EMAIL, "whatever-password") is None
    finally:
        session.close()

    assert len(bcrypt_calls) == 1
    assert bcrypt_calls[0].startswith("$2")


def test_an_inactive_account_still_runs_bcrypt(bcrypt_calls):

    session = get_session()
    try:
        assert user_admin.authenticate(session, INACTIVE_EMAIL, PASSWORD) is None
    finally:
        session.close()

    assert len(bcrypt_calls) == 1


def test_every_login_failure_costs_one_bcrypt_check(bcrypt_calls):

    session = get_session()
    try:
        assert user_admin.authenticate(session, UNKNOWN_EMAIL, "x" * 10) is None
        assert user_admin.authenticate(session, ADMIN_EMAIL, "wrong-password") is None
        assert user_admin.authenticate(session, INACTIVE_EMAIL, "wrong-password") is None
        assert user_admin.authenticate(session, ADMIN_EMAIL, PASSWORD) is not None
    finally:
        session.close()

    assert len(bcrypt_calls) == 4


def test_the_login_response_is_identical_for_unknown_and_wrong_password():

    client = _client("192.0.2.201")
    unknown = _login(client, UNKNOWN_EMAIL, "wrong-password")
    wrong = _login(client, ADMIN_EMAIL, "wrong-password")

    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json() == wrong.json()


@pytest.mark.parametrize("password", [
    "a" * 73,
    "é" * 37,           # 37 characters, 74 bytes
    "Pässwörd-" * 10,   # well over
])
def test_creating_an_account_with_an_over_long_password_is_a_400(password):

    client = _token_client(SUPER_EMAIL)
    email = "pytest.auth.longpw@nasscomfoundation.org"

    try:
        response = client.post("/users", json={"email": email, "password": password, "role": "admin"})
        assert response.status_code == 400, response.text
        assert "72 bytes" in response.json()["detail"]
    finally:
        session = get_session()
        session.query(User).filter(User.email == email).delete(synchronize_session=False)
        session.commit()
        session.close()


def test_a_72_byte_password_is_still_accepted():

    client = _token_client(SUPER_EMAIL)
    email = "pytest.auth.maxpw@nasscomfoundation.org"
    password = "é" * 36  # exactly 72 bytes

    try:
        response = client.post("/users", json={"email": email, "password": password, "role": "admin"})
        assert response.status_code == 201, response.text
        assert _login(_client("192.0.2.202"), email, password).status_code == 200
    finally:
        session = get_session()
        session.query(User).filter(User.email == email).delete(synchronize_session=False)
        session.commit()
        session.close()


def test_set_password_refuses_an_over_long_password():

    session = get_session()
    try:
        user, error = user_admin.set_password(session, ADMIN_EMAIL, "a" * 73)
        assert user is None
        assert "72 bytes" in error
    finally:
        session.close()


# =========================================================
# F7 - the audit "who" is the signed-in user
# =========================================================

@pytest.fixture
def f7_world():

    def cleanup():
        session = get_session()
        participant_ids = select(Participant.id).where(Participant.email.like(f"{PARTICIPANT_PREFIX}%"))
        session.query(ReconciliationMapping).filter(
            ReconciliationMapping.registered_participant_id.in_(participant_ids)
        ).delete(synchronize_session=False)
        session.query(ParticipantAuditLog).filter(
            ParticipantAuditLog.participant_id.in_(participant_ids)
        ).delete(synchronize_session=False)
        cycle_ids = select(ReportingCycle.id).where(ReportingCycle.cohort == CYCLE_COHORT)
        session.query(UnmatchedAttendee).filter(
            UnmatchedAttendee.reporting_cycle_id.in_(cycle_ids)
        ).delete(synchronize_session=False)
        session.query(ReportingCycle).filter(ReportingCycle.cohort == CYCLE_COHORT).delete(
            synchronize_session=False
        )
        session.query(Participant).filter(Participant.email.like(f"{PARTICIPANT_PREFIX}%")).delete(
            synchronize_session=False
        )
        session.commit()
        session.close()

    cleanup()

    session = get_session()
    company = session.execute(select(Company).order_by(Company.id)).scalars().first()
    technology = session.execute(select(Technology).order_by(Technology.id)).scalars().first()
    assert company is not None and technology is not None, "needs the seeded companies/technologies"

    cycle = ReportingCycle(cohort=CYCLE_COHORT, phase="1", month="June", year="2026")
    session.add(cycle)
    session.flush()

    unmatched = UnmatchedAttendee(
        reporting_cycle_id=cycle.id, technology_id=technology.id,
        raw_email=f"{PARTICIPANT_PREFIX}guest@example-test.com", raw_name="Guest",
        attendance_minutes=30, classification="Needs Review",
    )
    session.add(unmatched)
    session.commit()

    world = {"company_id": company.id, "unmatched_id": unmatched.id}
    session.close()

    try:
        yield world
    finally:
        cleanup()


def _audit_changed_by(participant_id):
    session = get_session()
    try:
        return {
            (row.field, row.changed_by)
            for row in session.execute(
                select(ParticipantAuditLog).where(ParticipantAuditLog.participant_id == participant_id)
            ).scalars()
        }
    finally:
        session.close()


def test_participant_create_and_update_record_the_signed_in_user(f7_world):

    client = _token_client(ADMIN_EMAIL)

    created = client.post("/participants", json={
        "name": "Pytest Seven", "email": f"{PARTICIPANT_PREFIX}seven@example-test.com",
        "company_id": f7_world["company_id"], "changed_by": SPOOFED_NAME,
    })
    assert created.status_code == 201, created.text
    participant_id = created.json()["id"]

    updated = client.patch(f"/participants/{participant_id}", json={
        "name": "Pytest Seven Renamed", "changed_by": SPOOFED_NAME,
    })
    assert updated.status_code == 200, updated.text

    who = _audit_changed_by(participant_id)
    assert len(who) >= 2  # the create, and the rename
    assert {changed_by for _, changed_by in who} == {ADMIN_EMAIL}


def test_participant_create_without_changed_by_records_the_user_not_api(f7_world):

    client = _token_client(ADMIN_EMAIL)

    created = client.post("/participants", json={
        "name": "Pytest Eight", "email": f"{PARTICIPANT_PREFIX}eight@example-test.com",
        "company_id": f7_world["company_id"],
    })
    assert created.status_code == 201, created.text

    who = _audit_changed_by(created.json()["id"])
    assert who
    assert {changed_by for _, changed_by in who} == {ADMIN_EMAIL}


def test_deactivate_and_reactivate_ignore_a_changed_by_query_parameter(f7_world):

    client = _token_client(ADMIN_EMAIL)

    participant_id = client.post("/participants", json={
        "name": "Pytest Nine", "email": f"{PARTICIPANT_PREFIX}nine@example-test.com",
        "company_id": f7_world["company_id"],
    }).json()["id"]

    assert client.post(
        f"/participants/{participant_id}/deactivate",
        params={"changed_by": SPOOFED_NAME, "reason": "left"},
    ).status_code == 200
    assert client.post(
        f"/participants/{participant_id}/reactivate",
        params={"changed_by": SPOOFED_NAME},
    ).status_code == 200

    who = {changed_by for _, changed_by in _audit_changed_by(participant_id)}
    assert who == {ADMIN_EMAIL}


def test_reconciliation_approve_records_the_signed_in_user(f7_world):

    client = _token_client(ADMIN_EMAIL)

    participant_id = client.post("/participants", json={
        "name": "Pytest Ten", "email": f"{PARTICIPANT_PREFIX}ten@example-test.com",
        "company_id": f7_world["company_id"],
    }).json()["id"]

    approved = client.post("/reconciliation/mappings/approve", json={
        "source_email": f"{PARTICIPANT_PREFIX}ten.alias@example-test.com",
        "registered_participant_id": participant_id,
        "approved_by": SPOOFED_NAME,
    })
    assert approved.status_code == 200, approved.text
    assert approved.json()["approved_by"] == ADMIN_EMAIL


def test_reconciliation_approve_no_longer_requires_approved_by(f7_world):

    client = _token_client(ADMIN_EMAIL)

    participant_id = client.post("/participants", json={
        "name": "Pytest Eleven", "email": f"{PARTICIPANT_PREFIX}eleven@example-test.com",
        "company_id": f7_world["company_id"],
    }).json()["id"]

    approved = client.post("/reconciliation/mappings/approve", json={
        "source_email": f"{PARTICIPANT_PREFIX}eleven.alias@example-test.com",
        "registered_participant_id": participant_id,
    })
    assert approved.status_code == 200, approved.text
    assert approved.json()["approved_by"] == ADMIN_EMAIL


def test_reconciliation_reject_and_reset_record_the_signed_in_user(f7_world):

    client = _token_client(ADMIN_EMAIL)
    row_id = f7_world["unmatched_id"]

    rejected = client.post(f"/reconciliation/pending/{row_id}/reject", json={
        "reviewed_by": SPOOFED_NAME, "reason": "a guest",
    })
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["reviewed_by"] == ADMIN_EMAIL

    reset = client.post(f"/reconciliation/pending/{row_id}/reset", json={"reviewed_by": SPOOFED_NAME})
    assert reset.status_code == 200, reset.text
    assert reset.json()["reviewed_by"] == ADMIN_EMAIL


def test_reconciliation_reject_and_reset_work_without_a_reviewed_by(f7_world):
    """What the updated frontend sends: no identity at all, and no
    body for reset."""

    client = _token_client(ADMIN_EMAIL)
    row_id = f7_world["unmatched_id"]

    rejected = client.post(f"/reconciliation/pending/{row_id}/reject", json={"reason": None})
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["reviewed_by"] == ADMIN_EMAIL

    reset = client.post(f"/reconciliation/pending/{row_id}/reset")
    assert reset.status_code == 200, reset.text
    assert reset.json()["reviewed_by"] == ADMIN_EMAIL
