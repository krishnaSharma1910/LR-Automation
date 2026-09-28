"""
=========================================================
Learning Report Automation

Module:
    tests/conftest.py

Purpose:
    F13 (REVIEW_2026-09.md): refuse to even start the suite if any
    *_DATABASE_URL in the environment points anywhere but localhost.

    This suite writes to and deletes from whatever those variables
    name - every _cleanup() here does real DELETEs, and
    tests/test_schema_check.py runs a real alembic downgrade then
    upgrade against the target database. DEPLOYMENT.md tells
    operators to point DATABASE_URL at a Neon branch for a one-off
    `alembic upgrade`; if pytest is ever run in that same shell
    afterwards, it deletes and modifies rows there instead of
    locally. This has to run before collection, not inside a
    fixture, so a mispointed shell fails before a single test body
    executes.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from urllib.parse import urlsplit


def _hostname(value: str) -> str:
    """Accepts both a SQLAlchemy/libpq URL (postgresql://host/db) and
    a libpq keyword DSN (host=... dbname=...), since either is valid
    for DATABASE_URL. An unparseable or host-less value (e.g. a bare
    sqlite:/// path, or a unix-socket DSN) returns "" - no network
    host means it can't be a remote database, so it is left alone
    rather than guessed at."""

    value = value.strip()

    if "://" in value:
        return (urlsplit(value).hostname or "").lower()

    for token in value.split():
        if token.lower().startswith("host="):
            return token.split("=", 1)[1].strip("'\"").lower()

    return ""


LOCAL_HOSTNAMES = {"localhost", "127.0.0.1", "::1"}


def pytest_configure(config) -> None:

    import os

    import pytest

    offending = []

    for name, value in os.environ.items():

        if name != "DATABASE_URL" and not name.endswith("_DATABASE_URL"):
            continue

        if not value:
            continue

        host = _hostname(value)

        if host and host not in LOCAL_HOSTNAMES:
            offending.append(f"{name} -> {host}")

    if offending:
        details = "; ".join(offending)
        # UsageError (not a bare exception) is how a plugin cleanly
        # rejects an invalid run from pytest_configure - it prints
        # just this message and exits non-zero, rather than pytest
        # reporting an INTERNALERROR/traceback for what is a
        # deliberate, expected refusal.
        raise pytest.UsageError(
            "Refusing to run pytest: found a non-localhost database URL "
            f"in the environment ({details}). This suite deletes and "
            "modifies real rows in whatever database these variables "
            "name, and tests/test_schema_check.py runs a real alembic "
            "downgrade/upgrade against it. Never run it against Neon, "
            "Render, or any shared database - unset the variable or "
            "point it at localhost first."
        )
