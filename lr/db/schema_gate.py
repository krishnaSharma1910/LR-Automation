"""
=========================================================
Learning Report Automation

Module:
    schema_gate.py

Purpose:
    A deploy-time gate for production's Render Build Command:

        pip install -r requirements.txt && python -m lr.db.schema_gate

    Checks, never migrates. Compares this service's own database
    (its own DATABASE_URL) with this commit's migration head using
    the same check_schema_version() the running app uses, and exits
    non-zero when the database is behind, never migrated, or
    unreachable. A failed build fails the deploy, and Render keeps
    the previous version serving.

    A database AHEAD of this commit passes, for the same reason the
    startup check lets it through: DEPLOYMENT.md has you migrate
    production before pushing, so every release with a migration
    briefly runs older code against a newer database.

    Fails closed on a non-Postgres URL. lr/db/session.py falls back
    to a local SQLite file when DATABASE_URL is unset, and the
    startup check skips SQLite entirely - on a build box that would
    be a misconfigured service passing the gate.

    Staging doesn't use this - its Build Command runs
    `alembic upgrade head` instead (see DEPLOYMENT.md).

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import sys

from sqlalchemy.engine import Engine
from sqlalchemy.engine.url import make_url

from lr.db.schema_check import build_check_engine, check_schema_version


def gate(engine: Engine) -> int:
    """0 when this database can safely run this commit, 1 otherwise."""

    status = check_schema_version(engine, is_postgres=True)

    print(f"schema gate: {'PASS' if status.ok else 'FAIL'} - {status.detail}")

    return 0 if status.ok else 1


def run(database_url: str) -> int:

    # Same shape as alembic/env.py's "alembic target:" line, so the
    # build log names which database was checked.
    target = make_url(database_url)
    print(f"schema gate target: {target.host or '(local file)'}/{target.database}")

    if not database_url.startswith("postgresql"):
        print(
            "schema gate: FAIL - DATABASE_URL is not a Postgres URL. It is "
            "probably unset on this service, and the app would fall back "
            "to a local SQLite file."
        )
        return 1

    return gate(build_check_engine(database_url))


if __name__ == "__main__":

    from lr.db.session import DATABASE_URL

    sys.exit(run(DATABASE_URL))
