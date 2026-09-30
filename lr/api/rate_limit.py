"""
=========================================================
Learning Report Automation

Module:
    rate_limit.py

Purpose:
    Basic brute-force protection for /auth/login - the one
    endpoint an attacker can hammer without already having a
    valid session. Fixed-window limiter, keyed by client IP:
    too many failed attempts in the window returns 429 with an
    identical message regardless of whether the email being
    tried is real, so the rate limit itself can't be used to
    enumerate accounts (only per-credential success/failure
    would do that, and that's deliberately never revealed
    either - see lr/db/user_admin.py's authenticate()).

    Which IP (F6 in REVIEW_2026-09.md): behind Render's proxy
    the connecting address is the proxy's, so keying on it put
    every user in one bucket - five failed logins by anyone
    locked all staff out. client_ip() reads X-Forwarded-For, but
    ONLY when the connecting address is a proxy listed in
    LOGIN_RATE_LIMIT_TRUSTED_PROXIES (comma-separated IPs or
    CIDRs), and then takes the right-most address that isn't a
    trusted proxy - the one the trusted proxy itself saw. A
    client can write anything it likes into X-Forwarded-For, but
    only to the LEFT of what the proxy appends, so a spoofed
    entry is never the one chosen. Unset, the header is never
    read and the key is the connecting address - exactly the
    behaviour before this setting existed, never weaker.

    Keyed on the IP alone, not (IP, email): per-email buckets
    would give an attacker five fresh tries for every address
    they spray, and a per-email lock would let anyone lock a
    given account out - including the Power Automate send
    flow's.

    Memory: a client's timestamps are dropped once they fall out
    of the window, keys with none left are removed on a sweep at
    most once per window, and MAX_TRACKED_CLIENTS caps the table
    (the least recently seen clients go first).

    In-memory, so it resets on restart and doesn't share state
    across multiple server processes - fine for a single-
    instance testing deployment, not sufficient once this runs
    behind a load balancer or needs to survive restarts. A
    persistent/shared store (Redis, or a database table) would
    be the real-production version of this.

Version:
    v1.1.0

Author:
    Krishna Sharma
=========================================================
"""

import ipaddress
import logging
import os
import time

from fastapi import HTTPException, Request, status

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 5
WINDOW_SECONDS = 5 * 60
MAX_TRACKED_CLIENTS = 10_000

TRUSTED_PROXIES_ENV = "LOGIN_RATE_LIMIT_TRUSTED_PROXIES"

_now = time.monotonic

_attempts: dict[str, list[float]] = {}
_last_sweep = 0.0
_warned_untrusted_forwarding = False


def _trusted_proxies() -> list:
    """
    The configured trusted proxy networks. Read on every call so
    a change on Render applies on the next deploy and tests can
    override it. An entry that doesn't parse is skipped with a
    warning rather than crashing login - the rest still apply,
    and with none left the header is simply not trusted.
    """

    networks = []

    for entry in os.environ.get(TRUSTED_PROXIES_ENV, "").split(","):

        entry = entry.strip()

        if not entry:
            continue

        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            logger.warning("%s: ignoring invalid entry %r", TRUSTED_PROXIES_ENV, entry)

    return networks


def _parse_ip(value: str):
    try:
        return ipaddress.ip_address(value.strip())
    except ValueError:
        return None


def _is_trusted(address, networks) -> bool:
    return address is not None and any(address in network for network in networks)


def client_ip(request: Request) -> str:
    """
    The address to rate-limit on - see the module docstring.
    Never raises: a malformed header or address falls back to
    the connecting address.
    """

    peer = request.client.host if request.client else "unknown"
    networks = _trusted_proxies()
    forwarded = request.headers.getlist("x-forwarded-for")

    if not networks:
        _warn_once_if_forwarded(peer, forwarded)
        return peer

    if not _is_trusted(_parse_ip(peer), networks):
        return peer

    hops = [hop.strip() for header in forwarded for hop in header.split(",")]

    for hop in reversed(hops):

        address = _parse_ip(hop)

        if address is None:
            # Something unparseable where the trusted proxy's own
            # entry should be - don't guess past it.
            return peer

        if not _is_trusted(address, networks):
            return str(address)

    return peer


def _warn_once_if_forwarded(peer: str, forwarded: list) -> None:
    """
    A request that arrived through a proxy while no proxy is
    trusted: every client behind it shares one bucket. Said once
    per process, naming only the proxy's own address (never a
    client's), so the operator can set
    LOGIN_RATE_LIMIT_TRUSTED_PROXIES from the log.
    """

    global _warned_untrusted_forwarding

    if not forwarded or _warned_untrusted_forwarding:
        return

    _warned_untrusted_forwarding = True

    logger.warning(
        "Login rate limit: request arrived via a proxy at %s with "
        "X-Forwarded-For, but %s is not set, so every client behind that "
        "proxy shares one rate-limit bucket. See DEPLOYMENT.md.",
        peer, TRUSTED_PROXIES_ENV,
    )


def _prune(now: float) -> None:

    global _last_sweep

    if now - _last_sweep >= WINDOW_SECONDS:

        cutoff = now - WINDOW_SECONDS

        for key in [k for k, times in _attempts.items() if not times or times[-1] <= cutoff]:
            del _attempts[key]

        _last_sweep = now

    if len(_attempts) > MAX_TRACKED_CLIENTS:

        by_last_seen = sorted(_attempts, key=lambda k: _attempts[k][-1] if _attempts[k] else 0.0)

        for key in by_last_seen[: len(_attempts) - MAX_TRACKED_CLIENTS]:
            del _attempts[key]


def check_login_rate_limit(request: Request) -> None:
    """
    Call before attempting authentication. Raises 429 if this
    client has already made MAX_ATTEMPTS failed attempts within
    WINDOW_SECONDS.
    """

    key = client_ip(request)
    now = _now()
    cutoff = now - WINDOW_SECONDS

    _prune(now)

    recent = [t for t in _attempts.get(key, ()) if t > cutoff]

    if recent:
        _attempts[key] = recent
    else:
        _attempts.pop(key, None)

    if len(recent) >= MAX_ATTEMPTS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                "Too many login attempts. Please wait a few minutes "
                "and try again."
            ),
        )


def record_failed_login(request: Request) -> None:

    now = _now()

    _attempts.setdefault(client_ip(request), []).append(now)
    _prune(now)


def clear_login_attempts(request: Request | None = None) -> None:
    """Forget one client's failures (after a successful login),
    or, called with no request, everyone's (tests)."""

    if request is None:
        _attempts.clear()
        return

    _attempts.pop(client_ip(request), None)
