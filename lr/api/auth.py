"""
=========================================================
Learning Report Automation

Module:
    auth.py

Purpose:
    Authorization SCAFFOLDING only - deliberately not a real
    identity system yet, per the explicit instruction not to
    overbuild this before it's needed. What exists here is the
    SHAPE routes will depend on, so real authentication (a
    login flow, JWTs, sessions, whatever the frontend ends up
    using) can be dropped into get_current_user() later without
    touching every route that calls Depends(require_role(...)).

    Right now: every request is treated as an authenticated
    "system" user with every role. No login exists. Do not
    mistake this for real access control - there isn't any yet.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from dataclasses import dataclass, field

from fastapi import Depends, HTTPException, status


@dataclass
class CurrentUser:
    username: str
    roles: set[str] = field(default_factory=lambda: {"admin"})


def get_current_user() -> CurrentUser:
    """
    Placeholder - always returns a fixed, fully-privileged
    "system" user. Replace this function's body with real
    authentication later; every route already depends on it
    through require_role() below, so that's the only place a
    real login needs to be wired in.
    """

    return CurrentUser(username="system")


def require_role(*allowed_roles: str):
    """
    Returns a FastAPI dependency that checks the current user
    has one of allowed_roles. Since get_current_user() currently
    grants every role to everyone, this doesn't restrict
    anything yet - it exists so routes already declare their
    intended access level (e.g. Depends(require_role("admin"))
    on a write endpoint) and enforcement can be turned on later
    purely by changing get_current_user(), not every route.
    """

    def dependency(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:

        if not allowed_roles or user.roles & set(allowed_roles):
            return user

        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Requires one of roles: {allowed_roles}"
        )

    return dependency
