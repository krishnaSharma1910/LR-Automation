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

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from dataclasses import dataclass

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError, ProgrammingError

from config.settings import ROOT_DIR
from lr.core.logger import Logger


@dataclass(frozen=True)
class SchemaStatus:
    ok: bool
    repo_head: str | None
    db_version: str | None
    detail: str


def get_repo_head() -> str:
    """
    The migration this deployment's own alembic/versions/ directory
    considers current - read from the version files themselves, no
    database connection involved. Two different processes running
    two different commits will legitimately get two different
    answers from this function; that's the whole point.
    """

    config = Config(str(ROOT_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT_DIR / "alembic"))

    return ScriptDirectory.from_config(config).get_current_head()


def _get_db_version(engine: Engine) -> str | None:
    """
    None means no alembic_version row exists yet - a database that
    has never been migrated at all. Deliberately not conflated with
    "behind": an empty database gets its own message (run the
    migrations), not "drift" phrasing that implies it once matched
    and fell behind.
    """

    try:

        with engine.connect() as connection:

            row = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).first()

            return row[0] if row else None

    except (ProgrammingError, OperationalError):

        # alembic_version itself doesn't exist - genuinely unmigrated,
        # not a real error condition worth surfacing as one.
        return None


def check_schema_version(engine: Engine, *, is_postgres: bool) -> SchemaStatus:
    """
    The one function both app startup and tests call. Never raises -
    the caller decides what an unsafe SchemaStatus means for serving
    requests (see the startup-time 503 middleware in lr/api/app.py).
    """

    if not is_postgres:
        return SchemaStatus(
            ok=True, repo_head=None, db_version=None,
            detail="schema-drift check skipped (not Postgres)",
        )

    repo_head = get_repo_head()
    db_version = _get_db_version(engine)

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

    config = Config(str(ROOT_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT_DIR / "alembic"))
    script = ScriptDirectory.from_config(config)

    known_revisions = {revision.revision for revision in script.walk_revisions()}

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
