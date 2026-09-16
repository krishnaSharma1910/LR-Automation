"""
=========================================================
Learning Report Automation

Module:
    auth.py

Purpose:
    Client-credentials token acquisition for Microsoft Graph
    (lr/graph/client.py). GRAPH_TENANT_ID / GRAPH_CLIENT_ID /
    GRAPH_CLIENT_SECRET come from the environment (.env, never
    committed) - see .env.example.

    Deliberately does NOT raise at import time the way
    lr/api/security.py's JWT_SECRET_KEY does. JWT_SECRET_KEY is
    load-bearing for every request the app serves; these
    credentials are load-bearing only for meeting creation, and
    IT has not finished provisioning them yet (see
    ARCHITECTURE_CONTRACT.md). Hard-failing app boot in every
    environment - local dev, CI, tests, staging before IT
    finishes - would break every unrelated endpoint for a
    feature nobody is calling yet. The closer precedent is
    SEND_ENGINE_ENABLED's per-feature gating
    (lr/api/routers/send_engine.py): unconfigured reads as
    "this feature isn't available here", raised only when
    something actually tries to use it.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import os

import msal

GRAPH_SCOPE = ["https://graph.microsoft.com/.default"]
GRAPH_AUTHORITY_TEMPLATE = "https://login.microsoftonline.com/{tenant_id}"


class GraphNotConfiguredError(Exception):
    """GRAPH_TENANT_ID/GRAPH_CLIENT_ID/GRAPH_CLIENT_SECRET aren't all
    set in this deployment's environment yet - raised lazily, only
    when a caller actually needs a token, not at import time."""
    pass


class GraphAuthError(Exception):
    """MSAL reached Azure AD but did not return an access token -
    carries whatever error/error_description Azure AD gave back."""
    pass


# Built once per process and reused: acquire_token_for_client()
# returns a cached token until it's near expiry, then refreshes -
# rebuilding this object on every call would throw that caching away
# and hit the token endpoint on every single meeting creation.
_confidential_client: msal.ConfidentialClientApplication | None = None


def _client() -> msal.ConfidentialClientApplication:
    global _confidential_client

    if _confidential_client is not None:
        return _confidential_client

    tenant_id = os.environ.get("GRAPH_TENANT_ID")
    client_id = os.environ.get("GRAPH_CLIENT_ID")
    client_secret = os.environ.get("GRAPH_CLIENT_SECRET")

    if not (tenant_id and client_id and client_secret):
        raise GraphNotConfiguredError(
            "GRAPH_TENANT_ID, GRAPH_CLIENT_ID and GRAPH_CLIENT_SECRET must "
            "all be set (see .env.example) before any Graph call can be made."
        )

    _confidential_client = msal.ConfidentialClientApplication(
        client_id,
        authority=GRAPH_AUTHORITY_TEMPLATE.format(tenant_id=tenant_id),
        client_credential=client_secret,
    )
    return _confidential_client


def get_graph_token() -> str:
    result = _client().acquire_token_for_client(scopes=GRAPH_SCOPE)

    if "access_token" not in result:
        raise GraphAuthError(
            f"{result.get('error')}: {result.get('error_description')}"
        )

    return result["access_token"]
