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

    Roles and their grants live in lr/core/roles.py. The two
    human tiers form a ladder: "super_admin" holds "admin"'s
    grant too, so every require_role("admin") route admits both.
    "service" is a machine role on a separate branch - it holds
    only "service", so it reaches a route only if that route
    names it.

    A valid login is therefore not authorization on its own.
    Every data router requires a named role rather than just
    get_current_user, because once service accounts exist, being
    signed in no longer implies being a member of staff.

Version:
    v4.0.0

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
from lr.core.roles import ROLE_GRANTS, ROLES
from lr.db.models import User

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass
class CurrentUser:
    id: int
    email: str
    roles: set[str]


def roles_for(role: str) -> set[str]:
    """
    The grants a stored role carries. An unrecognised role gets no
    grants at all. This used to fall through to {"admin"}, which
    made any role string nobody had handled a silent full admin.
    """

    return set(ROLE_GRANTS.get(role, frozenset()))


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
    holds one of allowed_roles, on top of requiring a valid login
    (get_current_user already raises 401 for that).
    """

    # Checked when the route is declared, so a mistake fails at
    # import instead of in production. A typo'd role would lock
    # every caller out of that route; an empty call would quietly
    # admit anyone signed in, service accounts included.
    if not allowed_roles:
        raise ValueError("require_role() needs at least one role")

    unknown = set(allowed_roles) - ROLES

    if unknown:
        raise ValueError(f"require_role() given unknown role(s): {sorted(unknown)}")

    def dependency(
        user: CurrentUser = Depends(get_current_user),
    ) -> CurrentUser:

        if user.roles & set(allowed_roles):
            return user

        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Requires one of roles: {allowed_roles}",
        )

    return dependency
