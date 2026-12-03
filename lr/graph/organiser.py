"""
=========================================================
Learning Report Automation

Module:
    organiser.py

Purpose:
    The Teams organiser every Graph call acts as, read from the
    environment. Two forms, because Graph accepts different ones:

    - GRAPH_ORGANISER_UPN (an email): /users/{upn}/events -
      meeting creation.
    - GRAPH_ORGANISER_ID (the organiser's Entra object ID, a GUID):
      /users/{id}/onlineMeetings/... - the meeting lookup and both
      attendance calls. With application permissions this path
      rejects a UPN with 400 "The userId in request URL is not a
      valid GUID" (seen live, December 2026), so the ID is checked
      here and a UPN in this variable fails with a clear message
      instead of that 400.

    The ID is configured rather than looked up from the UPN because
    the lookup needs User.Read.All, a permission this app doesn't
    have and doesn't otherwise need.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import os
import re

ORGANISER_UPN_ENV = "GRAPH_ORGANISER_UPN"
ORGANISER_ID_ENV = "GRAPH_ORGANISER_ID"

_GUID = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.IGNORECASE,
)


class OrganiserNotConfiguredError(Exception):
    """An organiser env var is unset or malformed. Raised lazily, at
    the Graph call that needs it - never at app start, same as
    lr.graph.auth.GraphNotConfiguredError."""
    pass


def organiser_upn() -> str:
    upn = os.environ.get(ORGANISER_UPN_ENV, "").strip()
    if not upn:
        raise OrganiserNotConfiguredError(
            f"{ORGANISER_UPN_ENV} is not set (see .env.example)"
        )
    return upn


def organiser_id() -> str:
    organiser = os.environ.get(ORGANISER_ID_ENV, "").strip()
    if not organiser:
        raise OrganiserNotConfiguredError(
            f"{ORGANISER_ID_ENV} is not set (see .env.example)"
        )
    if not _GUID.match(organiser):
        raise OrganiserNotConfiguredError(
            f"{ORGANISER_ID_ENV} must be the organiser's Entra object ID "
            "(a GUID like 00000000-0000-0000-0000-000000000000), not an "
            "email - Graph's onlineMeetings calls reject a UPN"
        )
    return organiser
