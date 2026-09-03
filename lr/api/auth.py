"""
=========================================================
Learning Report Automation

Module:
    auth.py

Purpose:
    FastAPI auth dependencies - who's making this request, and
    are they allowed to. Real login (email/password against the
    users table, JWT session token) plus real roles: a JWT only
    ever encodes the email (see security.py), never the role, so
    get_current_user() looks the account up fresh on every
    request - a role change (or a deactivated account) takes
    effect on the very next request, not whenever some cached
    claim happens to expire.

    Two roles exist: "admin" (everything the app already does -
    roster, attendance, reports, reset/replace snapshots) and
    "super_admin" (admin, plus managing who else is an admin and
    structural config - see lr/api/routers/users.py). A super_
    admin's roles set is a strict superset of an admin's, so
    every existing require_role("admin") route keeps working
    unchanged; only routes that specifically call
    require_role("super_admin") are new gates.

Version:
    v3.0.0

Author:
    Krishna Sharma
=========================================================
"""

from dataclasses import dataclass

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from lr.api.dependencies import get_db
from lr.api.security import decode_access_token
from lr.db.models import User

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass
class CurrentUser:
    id: int
    email: str
    roles: set[str]


def roles_for(role: str) -> set[str]:
    """A super_admin can do everything an admin can, so its role
    set includes "admin" too - see module docstring."""

    return {"admin", "super_admin"} if role == "super_admin" else {"admin"}


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> CurrentUser:

    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )

    email = decode_access_token(credentials.credentials)

    if email is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session - please log in again",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()

    # Covers a deleted account and a deactivated one identically - a
    # still-valid JWT for either must not keep working. Same generic
    # "log in again" message as an invalid token, for the same
    # reason the login route doesn't distinguish "wrong password"
    # from "no such account".
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session - please log in again",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return CurrentUser(id=user.id, email=user.email, roles=roles_for(user.role))


def require_role(*allowed_roles: str):
    """
    Returns a FastAPI dependency that checks the current user
    has one of allowed_roles, on top of requiring a valid login
    (get_current_user already raises 401 for that).
    """

    def dependency(
        user: CurrentUser = Depends(get_current_user),
    ) -> CurrentUser:

        if not allowed_roles or user.roles & set(allowed_roles):
            return user

        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Requires one of roles: {allowed_roles}",
        )

    return dependency
