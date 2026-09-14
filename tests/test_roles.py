"""
=========================================================
Learning Report Automation

Module:
    test_roles.py

Purpose:
    Proves the role lattice in lr/core/roles.py, and that the
    "service" role is strictly narrower than "admin". Runs
    against a real database, same convention as test_users.py
    (real throwaway accounts, removed afterwards). Covers:

    - roles_for(): the human ladder is unchanged, "service" sits
      on a separate branch, and an unknown role gets NO grants
      (it used to become a silent admin).
    - Drift: code, user_admin and the users.role CHECK constraint
      all agree on which roles exist.
    - require_role() refuses unknown or missing role names at
      declaration time.
    - The live access matrix, enumerated from the app's own
      OpenAPI schema so a newly added route is covered without
      anyone remembering to add it here: a service account is
      refused (403) by every route not in SERVICE_ALLOWED, while
      admin and super_admin keep exactly the access they had.

Usage:
    pytest tests/test_roles.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from lr.api.app import app
from lr.api.auth import require_role, roles_for
from lr.core.roles import ROLE_GRANTS, ROLES
from lr.db import user_admin
from lr.db.models import User
from lr.db.session import get_session

client = TestClient(app)

PASSWORD = "PytestRolesOnly123!"

ACCOUNTS = {
    "admin": "pytest.roles.admin@nasscomfoundation.org",
    "super_admin": "pytest.roles.super@nasscomfoundation.org",
    "service": "pytest.roles.service@nasscomfoundation.org",
}

# Reachable without any login at all.
PUBLIC = {("POST", "/auth/login"), ("GET", "/health")}

# The service role's complete permission set. An endpoint a
# service account may call is added here deliberately, in the same
# change that adds the route - never inferred.
SERVICE_ALLOWED = {("GET", "/auth/me"), ("POST", "/auth/logout")}

# Never a real row, so a route that wrongly let a request through
# would 404 rather than act on real data.
NONEXISTENT_ID = "999999999"


def _operations() -> list[tuple[str, str]]:
    paths = app.openapi()["paths"]
    return sorted(
        (method.upper(), path)
        for path, operations in paths.items()
        for method in operations
        if method.upper() in {"GET", "POST", "PUT", "PATCH", "DELETE"}
    )


def _url(path: str) -> str:
    return re.sub(r"\{[^}]+\}", NONEXISTENT_ID, path)


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _delete_accounts(emails) -> None:
    session = get_session()
    session.query(User).filter(User.email.in_(list(emails))).delete(
        synchronize_session=False
    )
    session.commit()
    session.close()


@pytest.fixture(scope="module")
def tokens():

    _delete_accounts(ACCOUNTS.values())

    session = get_session()
    for role, email in ACCOUNTS.items():
        _, error = user_admin.create_user(session, email, PASSWORD, role=role)
        assert error is None, error
    session.close()

    try:
        issued = {}
        for role, email in ACCOUNTS.items():
            response = client.post(
                "/auth/login", json={"email": email, "password": PASSWORD}
            )
            assert response.status_code == 200, response.text
            issued[role] = response.json()["access_token"]
        yield issued
    finally:
        _delete_accounts(ACCOUNTS.values())


# ---------------------------------------------------------
# The lattice itself
# ---------------------------------------------------------

def test_human_roles_keep_their_ladder():
    assert roles_for("admin") == {"admin"}
    assert roles_for("super_admin") == {"admin", "super_admin"}


def test_service_is_not_on_the_admin_ladder():
    assert roles_for("service") == {"service"}
    assert "admin" not in roles_for("service")
    assert "service" not in roles_for("admin") | roles_for("super_admin")


@pytest.mark.parametrize("role", ["", "Admin", "SUPER_ADMIN", "superadmin", "root"])
def test_an_unknown_role_gets_no_grants(role):
    assert roles_for(role) == set()


def test_require_role_refuses_an_unknown_role_name():
    with pytest.raises(ValueError):
        require_role("adimn")


def test_require_role_refuses_to_be_called_with_no_roles():
    with pytest.raises(ValueError):
        require_role()


# ---------------------------------------------------------
# Code and database agree
# ---------------------------------------------------------

def test_code_agrees_on_which_roles_exist():
    assert set(ROLE_GRANTS) == ROLES
    assert user_admin.ROLES == ROLES
    for grants in ROLE_GRANTS.values():
        assert grants <= ROLES


@pytest.mark.parametrize("role", sorted(ROLES))
def test_database_accepts_every_role_the_code_grants(role):

    email = f"pytest.roles.accept.{role}@nasscomfoundation.org"
    session = get_session()

    try:
        session.add(User(email=email, password_hash="x", role=role, is_active=False))
        session.commit()
    finally:
        session.rollback()
        session.close()
        _delete_accounts([email])


def test_database_rejects_a_role_the_code_does_not_know():

    email = "pytest.roles.reject@nasscomfoundation.org"
    session = get_session()

    try:
        session.add(
            User(email=email, password_hash="x", role="superuser", is_active=False)
        )
        with pytest.raises(IntegrityError):
            session.commit()
    finally:
        session.rollback()
        session.close()
        _delete_accounts([email])


# ---------------------------------------------------------
# The live access matrix
# ---------------------------------------------------------

def test_login_reports_only_the_service_grant(tokens):
    me = client.get("/auth/me", headers=_auth(tokens["service"]))
    assert me.status_code == 200
    assert me.json()["roles"] == ["service"]


@pytest.mark.parametrize(
    "method,path", [op for op in _operations() if op not in PUBLIC]
)
def test_service_account_is_refused_outside_its_permission_set(tokens, method, path):

    response = client.request(method, _url(path), headers=_auth(tokens["service"]))

    if (method, path) in SERVICE_ALLOWED:
        assert response.status_code != 403, f"{method} {path}"
    else:
        assert response.status_code == 403, (
            f"{method} {path} returned {response.status_code} to a service account"
        )


@pytest.mark.parametrize(
    "path", [path for method, path in _operations()
             if method == "GET" and (method, path) not in PUBLIC]
)
def test_human_roles_keep_their_read_access(tokens, path):
    """GET only - never exercises a write as a real admin. Write
    access for humans is covered by test_api.py and test_users.py."""

    url = _url(path)

    assert client.get(url, headers=_auth(tokens["super_admin"])).status_code != 403

    admin_status = client.get(url, headers=_auth(tokens["admin"])).status_code

    if path.startswith("/users"):
        assert admin_status == 403
    else:
        assert admin_status != 403
