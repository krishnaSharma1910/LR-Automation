"""
=========================================================
Learning Report Automation

Module:
    test_schema_check.py

Purpose:
    Proves lr/db/schema_check.py's check_schema_version() against
    every state a database can actually be in relative to this
    repo's migration head:

    - exact match (ok)
    - behind (a known ancestor revision - unsafe, this is the real
      shape of all four schema-drift incidents so far)
    - ahead / unrecognized (the sanctioned migrate-then-push
      window - NOT treated as drift; see the module docstring for
      why a naive equality check would be wrong here)
    - never migrated at all (no alembic_version table - a distinct
      message from "behind", not the same failure mode)
    - skipped entirely when not Postgres

    Uses a real in-memory SQLite engine standing in for "some
    database" - check_schema_version() only ever runs a plain
    `SELECT version_num FROM alembic_version`, so the dialect
    underneath doesn't matter for what's under test here. Always
    reads this repo's REAL alembic/versions/ directory for the
    ancestor-chain logic - nothing about the migration graph itself
    is faked.

Usage:
    pytest tests/test_schema_check.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from lr.api.app import SKIP_SCHEMA_DRIFT_CHECK_ENV, app
from lr.db.schema_check import SchemaStatus, check_schema_version, get_repo_head

# Bump this alongside get_repo_head() whenever a new migration lands -
# a stale value here is a signal this test needs updating, not a bug
# in the function.
KNOWN_REPO_HEAD = "dbd49096fa92"

# A real, known-ancestor revision from this repo's own chain (the
# very first migration) - guaranteed to stay an ancestor forever,
# unlike the current head, which moves.
KNOWN_ANCESTOR_REVISION = "5de8d3b7784e"


def _sqlite_engine_at(version_num: str | None):

    engine = create_engine("sqlite:///:memory:")

    if version_num is not None:

        with engine.begin() as connection:
            connection.execute(
                text(
                    "CREATE TABLE alembic_version "
                    "(version_num VARCHAR(32) NOT NULL)"
                )
            )
            connection.execute(
                text("INSERT INTO alembic_version VALUES (:v)"),
                {"v": version_num},
            )

    return engine


def test_get_repo_head_matches_this_repos_migration_chain():
    assert get_repo_head() == KNOWN_REPO_HEAD


def test_ok_when_db_at_repo_head():

    engine = _sqlite_engine_at(KNOWN_REPO_HEAD)
    status = check_schema_version(engine, is_postgres=True)

    assert status.ok is True
    assert status.repo_head == KNOWN_REPO_HEAD
    assert status.db_version == KNOWN_REPO_HEAD


def test_fails_when_db_is_behind_repo_head():

    engine = _sqlite_engine_at(KNOWN_ANCESTOR_REVISION)
    status = check_schema_version(engine, is_postgres=True)

    assert status.ok is False
    assert status.db_version == KNOWN_ANCESTOR_REVISION
    assert "BEHIND" in status.detail


def test_ok_when_db_is_ahead_or_unrecognized():
    """
    The exact case that makes this check correct rather than a
    liability: DEPLOYMENT.md's "migrate, then push" checklist means
    there's a sanctioned window where the database is ahead of the
    code still running against it. A revision this repo's migration
    history doesn't recognize at all must NOT fail the check, or
    every properly-sequenced deploy would 503 itself.
    """

    engine = _sqlite_engine_at("not_a_real_revision_id")
    status = check_schema_version(engine, is_postgres=True)

    assert status.ok is True
    assert status.db_version == "not_a_real_revision_id"


def test_fails_with_a_distinct_message_when_never_migrated():

    engine = _sqlite_engine_at(None)  # no alembic_version table at all
    status = check_schema_version(engine, is_postgres=True)

    assert status.ok is False
    assert status.db_version is None
    assert "never migrated" in status.detail


def test_skipped_entirely_when_not_postgres():
    """
    is_postgres=False short-circuits before ever touching the
    engine - passing one pointed at a deliberately-wrong version to
    prove the flag, not the DB state, is what's deciding here.
    """

    engine = _sqlite_engine_at(KNOWN_ANCESTOR_REVISION)
    status = check_schema_version(engine, is_postgres=False)

    assert status.ok is True
    assert status.repo_head is None
    assert status.db_version is None


# =========================================================
# Middleware integration - lr/api/app.py's
# block_requests_on_schema_drift
# =========================================================
#
# app.state.schema_status is set directly here rather than via a
# real drifted database, the same seam the middleware itself reads -
# TestClient(app) without a `with` block never runs the lifespan
# startup event that would normally populate it (see test_api.py's
# test_health), so this is what actually exercises the middleware.

def _set_schema_status(**overrides):
    defaults = dict(
        ok=True, repo_head="dbd49096fa92", db_version="dbd49096fa92",
        detail="test",
    )
    defaults.update(overrides)
    app.state.schema_status = SchemaStatus(**defaults)


def test_drift_blocks_every_route_before_auth_even_runs():
    """
    /companies requires the admin role - requesting it with no
    Authorization header at all and getting 503 back, not 401,
    proves the block happens in front of routing/auth entirely,
    not as some per-route check that could be missed on a new
    endpoint.
    """

    client = TestClient(app)
    _set_schema_status(ok=False, db_version="old_rev")

    try:

        for path in ["/health", "/companies"]:

            response = client.get(path)

            assert response.status_code == 503
            body = response.json()
            assert body["status"] == "schema_drift"
            assert body["db_version"] == "old_rev"

    finally:
        app.state.schema_status = None


def test_health_reports_schema_version_once_ok():

    client = TestClient(app)
    _set_schema_status(ok=True, db_version="dbd49096fa92")

    try:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json() == {
            "status": "ok", "schema_version": "dbd49096fa92",
        }
    finally:
        app.state.schema_status = None


def test_skip_env_var_bypasses_the_block(monkeypatch):

    monkeypatch.setenv(SKIP_SCHEMA_DRIFT_CHECK_ENV, "true")

    client = TestClient(app)
    _set_schema_status(ok=False, db_version="old_rev")

    try:
        response = client.get("/health")
        assert response.status_code == 200
    finally:
        app.state.schema_status = None
