"""
=========================================================
Learning Report Automation

Module:
    schema_check.py

Purpose:
    Startup-time schema-drift detection. Compares the database's
    alembic_version against this deployment's own migration head
    and reports whether it's safe to serve requests.

    Exists because a database missing a migration the deployed
    code already assumes has broken this project four times now
    (most recently 2026-09-21: roster_order shipped to production
    but not the send-engine-staging branch) - each time discovered
    by whichever request happened to touch the missing column/
    table first, not at deploy. This check moves that discovery to
    process startup, which happens on every deploy anyway.

    Postgres only. Local dev and the test suite default to a
    SQLite file with no persistent, shared alembic_version to
    drift against (and the sandbox tests migrate their own SQLite
    as a fixture already) - this only ever needs to engage for a
    real, shared Postgres database, which is exactly where drift
    between environments/branches is possible in the first place.

    A database at a revision this deployment's own migration
    history doesn't recognize is NOT treated as drift. Per
    DEPLOYMENT.md's "migrate, then push" checklist, there's a
    sanctioned window where the database is one migration ahead
    of the code still running against it - the code that hasn't
    been redeployed yet literally doesn't have that migration
    file in its own alembic/versions/, so from its point of view
    the database's revision is simply unrecognized, not "ahead"
    in any way it could reason about. Old code never queries a
    column/table it doesn't know about, so serving through that
    window is safe. Only a KNOWN revision that isn't this
    deployment's own head - necessarily an ancestor of it, since
    this repo's migration history is a single linear chain, never
    branched - means the database is actually behind what this
    code expects. That's the one case that's unsafe.

    A database that can't be reached at all is reported as exactly
    that (SchemaStatus.unreachable), never as "never migrated" or
    "behind" - those send whoever is on call looking for a missing
    migration when the real problem is the connection. The check
    connects through its own engine (build_check_engine()) with a
    connect timeout, so a database that accepts a TCP connection
    but never answers can't hang it indefinitely.

Version:
    v1.1.0

Author:
    Krishna Sharma
=========================================================
"""

import os
from dataclasses import dataclass
from functools import lru_cache

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from config.settings import ROOT_DIR
from lr.core.logger import Logger

CONNECT_TIMEOUT_ENV = "SCHEMA_CHECK_CONNECT_TIMEOUT_SECONDS"
DEFAULT_CONNECT_TIMEOUT_SECONDS = 5


@dataclass(frozen=True)
class SchemaStatus:
    ok: bool
    repo_head: str | None
    db_version: str | None
    detail: str
    # True only when the check couldn't talk to the database at all -
    # a different problem from drift, reported differently (see
    # lr/api/app.py's 503 body).
    unreachable: bool = False


class _DatabaseUnreachable(Exception):
    pass


def connect_timeout_seconds() -> int:
    """libpq's connect_timeout, in whole seconds - libpq treats any
    value under 2 as 2."""

    raw = os.environ.get(CONNECT_TIMEOUT_ENV, "").strip()

    try:
        value = int(raw) if raw else DEFAULT_CONNECT_TIMEOUT_SECONDS
    except ValueError:
        value = DEFAULT_CONNECT_TIMEOUT_SECONDS

    return max(2, value)


def build_check_engine(database_url: str) -> Engine:
    """
    The schema check's own engine: a connect timeout, so an
    unresponsive database fails the check in seconds instead of
    hanging it, and no pool (NullPool), since while healthy the
    check doesn't run at all and while failing it runs at most one
    at a time - there's nothing to reuse, and a pooled connection
    to a database that just went away is exactly what shouldn't be
    handed back.
    """

    return create_engine(
        database_url,
        connect_args={"connect_timeout": connect_timeout_seconds()},
        poolclass=NullPool,
    )


def _script_directory() -> ScriptDirectory:

    config = Config(str(ROOT_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT_DIR / "alembic"))

    return ScriptDirectory.from_config(config)


@lru_cache(maxsize=1)
def _migration_graph() -> tuple[str, frozenset[str]]:
    """(head, every known revision) - read from this deployment's own
    alembic/versions/ once per process. Those files never change
    under a running process, and re-parsing them on every re-check
    was pure overhead."""

    script = _script_directory()

    return (
        script.get_current_head(),
        frozenset(revision.revision for revision in script.walk_revisions()),
    )


def get_repo_head() -> str:
    """
    The migration this deployment's own alembic/versions/ directory
    considers current - read from the version files themselves, no
    database connection involved. Two different processes running
    two different commits will legitimately get two different
    answers from this function; that's the whole point.
    """

    return _migration_graph()[0]


def _get_db_version(engine: Engine) -> str | None:
    """
    None means no alembic_version table or row - a database that
    has never been migrated. Deliberately not conflated with
    "behind": an empty database gets its own message (run the
    migrations), not "drift" phrasing that implies it once matched
    and fell behind.

    Raises _DatabaseUnreachable when the database can't be reached
    or stops answering. The table's existence is checked explicitly
    rather than inferred from an error, because SQLite and Postgres
    report a missing table with different exception types - and
    Postgres reports an unreachable server with the same type
    (OperationalError) SQLite uses for a missing table.
    """

    try:

        with engine.connect() as connection:

            if not inspect(connection).has_table("alembic_version"):
                return None

            row = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).first()

            return row[0] if row else None

    except DBAPIError as exc:

        raise _DatabaseUnreachable(type(exc.orig or exc).__name__) from exc


def check_schema_version(engine: Engine, *, is_postgres: bool) -> SchemaStatus:
    """
    The one function both app startup and tests call. Never raises -
    the caller decides what an unsafe SchemaStatus means for serving
    requests (see the 503 middleware in lr/api/app.py). Blocking
    (it talks to the database): lr/api/app.py runs it in a
    threadpool, never on the event loop.
    """

    if not is_postgres:
        return SchemaStatus(
            ok=True, repo_head=None, db_version=None,
            detail="schema-drift check skipped (not Postgres)",
        )

    repo_head, known_revisions = _migration_graph()

    try:
        db_version = _get_db_version(engine)
    except _DatabaseUnreachable as exc:
        # The driver's message can carry the host name - fine for the
        # server log, not for a 503 body anyone can read.
        Logger.error(f"Schema check: database unreachable - {exc.__cause__}")
        return SchemaStatus(
            ok=False, repo_head=repo_head, db_version=None, unreachable=True,
            detail=(
                f"Database unreachable - the schema check could not connect to "
                f"or query it ({exc}). Check the database is up and DATABASE_URL is "
                f"right; the service recovers on its own once it answers."
            ),
        )

    if db_version is None:
        return SchemaStatus(
            ok=False, repo_head=repo_head, db_version=None,
            detail=(
                f"Database has no alembic_version - never migrated. "
                f"Run 'alembic upgrade head' against it (target: {repo_head})."
            ),
        )

    if db_version == repo_head:
        return SchemaStatus(
            ok=True, repo_head=repo_head, db_version=db_version,
            detail=f"Schema at repo head ({repo_head}).",
        )

    if db_version in known_revisions:
        return SchemaStatus(
            ok=False, repo_head=repo_head, db_version=db_version,
            detail=(
                f"Database is BEHIND this deployment - at {db_version}, "
                f"this code's migration head is {repo_head}. Apply the "
                f"missing migration(s) to this database before it can "
                f"safely serve requests."
            ),
        )

    # Not equal to this deployment's head, and not found anywhere in
    # this deployment's own migration history: the database has moved
    # to a revision this code doesn't have the migration file for yet -
    # the sanctioned migrate-then-push window, not drift.
    Logger.info(
        f"Database is at revision {db_version}, unrecognized by this "
        f"deployment's own migration history (head: {repo_head}) - "
        f"expected during a migrate-then-push window, not treated as "
        f"unsafe."
    )

    return SchemaStatus(
        ok=True, repo_head=repo_head, db_version=db_version,
        detail=(
            f"Database at {db_version}, ahead of/unrecognized by this "
            f"deployment's migration head ({repo_head}) - not drift."
        ),
    )
