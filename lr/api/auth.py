"""
=========================================================
Learning Report Automation

Module:
    auth.py

Purpose:
    FastAPI auth dependencies - who's making this request, and
    are they allowed to. Real login now (email/password against
    the users table, JWT session token), replacing the earlier
    always-admin placeholder.

    Every logged-in user currently gets the "admin" role - no
    role distinctions exist yet (operations vs. read-only, as
    discussed for later). require_role() is still here, and
    every write route already declares its intended level via
    it, so introducing real roles later is a change to
    get_current_user()'s role assignment, not to every route
    that calls Depends(require_role(...)).

Version:
    v2.0.0

Author:
    Krishna Sharma
=========================================================
"""

from dataclasses import dataclass

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from lr.api.security import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass
class CurrentUser:
    email: str
    roles: set[str]


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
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

    # Every authenticated user currently gets every role - see
    # module docstring.
    return CurrentUser(email=email, roles={"admin"})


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
