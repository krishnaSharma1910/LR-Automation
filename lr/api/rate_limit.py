"""
=========================================================
Learning Report Automation

Module:
    rate_limit.py

Purpose:
    Basic brute-force protection for /auth/login - the one
    endpoint an attacker can hammer without already having a
    valid session. Fixed-window limiter, keyed by client IP:
    too many attempts in the window returns 429 with an
    identical message regardless of whether the email being
    tried is real, so the rate limit itself can't be used to
    enumerate accounts (only per-credential success/failure
    would do that, and that's deliberately never revealed
    either - see lr/db/user_admin.py's authenticate()).

    In-memory, so it resets on restart and doesn't share state
    across multiple server processes - fine for a single-
    instance testing deployment, not sufficient once this runs
    behind a load balancer or needs to survive restarts. A
    persistent/shared store (Redis, or a database table) would
    be the real-production version of this.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import time
from collections import defaultdict

from fastapi import HTTPException, Request, status

MAX_ATTEMPTS = 5
WINDOW_SECONDS = 5 * 60

_attempts: dict[str, list[float]] = defaultdict(list)


def _client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def check_login_rate_limit(request: Request) -> None:
    """
    Call before attempting authentication. Raises 429 if this
    client has already made MAX_ATTEMPTS failed attempts within
    WINDOW_SECONDS.
    """

    key = _client_key(request)
    now = time.monotonic()
    cutoff = now - WINDOW_SECONDS

    _attempts[key] = [t for t in _attempts[key] if t > cutoff]

    if len(_attempts[key]) >= MAX_ATTEMPTS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                "Too many login attempts. Please wait a few minutes "
                "and try again."
            ),
        )


def record_failed_login(request: Request) -> None:
    _attempts[_client_key(request)].append(time.monotonic())


def clear_login_attempts(request: Request) -> None:
    _attempts.pop(_client_key(request), None)
