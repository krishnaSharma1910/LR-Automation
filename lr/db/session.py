"""
=========================================================
Learning Report Automation

Module:
    session.py

Purpose:
    Engine/session factory for the database layer.

    Reads DATABASE_URL from the environment so the same
    ORM models work against local SQLite (zero-install dev,
    default) or Postgres (the eventual multi-user target)
    without any schema or code change - only the connection
    string differs. Defaults to a local SQLite file under
    data/db/ when DATABASE_URL isn't set.

    A local .env file (gitignored - see .env.example for the
    template) is loaded automatically, so DATABASE_URL doesn't
    need to be set by hand in every new terminal. An OS-level
    environment variable, if already set, always wins over
    .env - load_dotenv() defaults to not overriding existing
    variables.

Version:
    v1.1.0

Author:
    Krishna Sharma
=========================================================
"""

import os

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from config.settings import DB_DIR, ROOT_DIR

load_dotenv(ROOT_DIR / ".env")

DEFAULT_SQLITE_URL = f"sqlite:///{(DB_DIR / 'lr_automation.db').as_posix()}"

DATABASE_URL = os.environ.get("DATABASE_URL", DEFAULT_SQLITE_URL)

_IS_SQLITE = DATABASE_URL.startswith("sqlite")

_connect_args = {"check_same_thread": False} if _IS_SQLITE else {}

# Postgres only, and deliberately so. Neon's free-tier compute
# auto-suspends after a few minutes idle, so a pooled connection can
# be dead by the time the next request borrows it: pool_pre_ping runs
# a cheap SELECT 1 first and transparently reconnects, turning what
# would be a raw psycopg2 OperationalError on the first request after
# any idle gap into a request that just works. pool_recycle retires
# connections before they get that stale in the first place.
#
# A local SQLite file has neither problem - it never goes stale and
# there's no network to drop - so applying these there would only add
# a pointless query per checkout and needless reconnects to the
# zero-install dev path.
_pool_args = {} if _IS_SQLITE else {"pool_pre_ping": True, "pool_recycle": 300}

engine = create_engine(DATABASE_URL, connect_args=_connect_args, **_pool_args)

SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_session() -> Session:
    return SessionLocal()
