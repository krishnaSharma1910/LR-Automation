"""
=========================================================
Learning Report Automation

Module:
    test_users.py

Purpose:
    Proves the two-tier role model (lr/api/auth.py's
    roles_for()) and the Super-Admin-only /users management
    routes, against the REAL production database - same
    convention as tests/test_api.py (real throwaway accounts,
    cleaned up after). Covers:

    - /auth/login and /auth/me both report the account's real
      roles now, not a hardcoded "admin".
    - A super_admin's roles are a strict superset of an admin's,
      so every existing require_role("admin") route stays open
      to a super_admin too.
    - /users itself requires "super_admin" specifically - a
      plain admin, even though every other write route is open
      to them, gets 403 here.
    - A Super Admin can create an account, list accounts, and
      deactivate one - deactivating immediately breaks that
      account's ability to authenticate (not just log in fresh,
      an ALREADY-ISSUED token stops working too).
    - A Super Admin can't deactivate their own account.

Usage:
    pytest tests/test_users.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import pytest
from fastapi.testclient import TestClient

from lr.api.app import app
from lr.db import user_admin
from lr.db.models import User
from lr.db.session import get_session

client = TestClient(app)

SUPER_ADMIN_EMAIL = "pytest.super.admin@nasscomfoundation.org"
SUPER_ADMIN_PASSWORD = "PytestSuperAdminOnly123!"

PLAIN_ADMIN_EMAIL = "pytest.plain.admin@nasscomfoundation.org"
PLAIN_ADMIN_PASSWORD = "PytestPlainAdminOnly123!"


@pytest.fixture(scope="module", autouse=True)
def _seed_accounts():

    session = get_session()
    user_admin.create_user(
        session, SUPER_ADMIN_EMAIL, SUPER_ADMIN_PASSWORD, role="super_admin"
    )
    user_admin.create_user(
        session, PLAIN_ADMIN_EMAIL, PLAIN_ADMIN_PASSWORD, role="admin"
    )
    session.close()

    yield

    session = get_session()
    session.query(User).filter(
        User.email.in_([SUPER_ADMIN_EMAIL, PLAIN_ADMIN_EMAIL])
    ).delete(synchronize_session=False)
    session.commit()
    session.close()


def _login(email: str, password: str) -> str:
    response = client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


@pytest.fixture
def super_admin_client():
    c = TestClient(app)
    token = _login(SUPER_ADMIN_EMAIL, SUPER_ADMIN_PASSWORD)
    c.headers.update({"Authorization": f"Bearer {token}"})
    return c


@pytest.fixture
def admin_client():
    c = TestClient(app)
    token = _login(PLAIN_ADMIN_EMAIL, PLAIN_ADMIN_PASSWORD)
    c.headers.update({"Authorization": f"Bearer {token}"})
    return c


def test_login_reports_real_roles():

    response = client.post(
        "/auth/login",
        json={"email": SUPER_ADMIN_EMAIL, "password": SUPER_ADMIN_PASSWORD},
    )
    assert response.status_code == 200
    assert set(response.json()["roles"]) == {"admin", "super_admin"}

    response = client.post(
        "/auth/login",
        json={"email": PLAIN_ADMIN_EMAIL, "password": PLAIN_ADMIN_PASSWORD},
    )
    assert response.status_code == 200
    assert set(response.json()["roles"]) == {"admin"}


def test_me_reports_real_roles(admin_client, super_admin_client):
    assert set(admin_client.get("/auth/me").json()["roles"]) == {"admin"}
    assert set(super_admin_client.get("/auth/me").json()["roles"]) == {
        "admin",
        "super_admin",
    }


def test_super_admin_can_still_use_plain_admin_routes(super_admin_client):
    """roles_for("super_admin") includes "admin" - every existing
    require_role("admin") route must stay open to a super_admin."""

    response = super_admin_client.get("/participants?page=1&page_size=1")
    assert response.status_code == 200


def test_users_requires_authentication():
    response = TestClient(app).get("/users")
    assert response.status_code == 401


def test_users_requires_super_admin_not_just_admin(admin_client):
    response = admin_client.get("/users")
    assert response.status_code == 403


def test_super_admin_can_list_and_create_users(super_admin_client):

    listing = super_admin_client.get("/users")
    assert listing.status_code == 200
    emails = {u["email"] for u in listing.json()}
    assert SUPER_ADMIN_EMAIL in emails
    assert PLAIN_ADMIN_EMAIL in emails

    new_email = "pytest.created.by.super.admin@nasscomfoundation.org"

    try:
        created = super_admin_client.post(
            "/users",
            json={"email": new_email, "password": "SomeLongPassword123!", "role": "admin"},
        )
        assert created.status_code == 201, created.text
        assert created.json()["role"] == "admin"
        assert created.json()["is_active"] is True

        duplicate = super_admin_client.post(
            "/users",
            json={"email": new_email, "password": "AnotherPassword123!", "role": "admin"},
        )
        assert duplicate.status_code == 400

    finally:
        session = get_session()
        session.query(User).filter_by(email=new_email).delete()
        session.commit()
        session.close()


def test_deactivating_an_account_breaks_its_existing_token(super_admin_client):

    session = get_session()
    target, _ = user_admin.create_user(
        session,
        "pytest.deactivate.target@nasscomfoundation.org",
        "TargetPassword123!",
        role="admin",
    )
    target_id = target.id
    session.close()

    try:
        # A token issued BEFORE deactivation - proves get_current_user
        # checks is_active fresh on every request, not just at login.
        token = _login(
            "pytest.deactivate.target@nasscomfoundation.org", "TargetPassword123!"
        )
        target_client = TestClient(app)
        target_client.headers.update({"Authorization": f"Bearer {token}"})
        assert target_client.get("/auth/me").status_code == 200

        deactivate = super_admin_client.post(f"/users/{target_id}/deactivate")
        assert deactivate.status_code == 200
        assert deactivate.json()["is_active"] is False

        # The SAME already-issued token must stop working immediately.
        assert target_client.get("/auth/me").status_code == 401

        reactivate = super_admin_client.post(f"/users/{target_id}/reactivate")
        assert reactivate.status_code == 200
        assert reactivate.json()["is_active"] is True

    finally:
        session = get_session()
        session.query(User).filter_by(id=target_id).delete()
        session.commit()
        session.close()


def test_super_admin_cannot_deactivate_own_account(super_admin_client):

    me = super_admin_client.get("/auth/me").json()
    users_list = super_admin_client.get("/users").json()
    self_id = next(u["id"] for u in users_list if u["email"] == me["email"])

    response = super_admin_client.post(f"/users/{self_id}/deactivate")
    assert response.status_code == 409
