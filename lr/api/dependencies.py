"""
=========================================================
Learning Report Automation

Module:
    dependencies.py

Purpose:
    Shared FastAPI dependencies: a per-request database
    session, and pagination parameters every list endpoint
    takes the same way.

Version:
    v1.1.0

Author:
    Krishna Sharma
=========================================================
"""

from fastapi import Query
from sqlalchemy.orm import Session

from lr.db.sandbox_session import get_sandbox_session
from lr.db.session import get_session


def get_db():
    """
    Yields one session per request, always closed afterward -
    the FastAPI-native equivalent of the get_session()/
    db_session.close() pairing main.py already does by hand
    for CLI runs.
    """

    session = get_session()

    try:
        yield session
    finally:
        session.close()


def get_sandbox_db():
    """
    Same shape as get_db(), bound to the roster-snapshot sandbox
    database instead of production (see
    lr/db/sandbox_session.py and ROSTER_SNAPSHOTS.md). Used only
    by /beta/... routes.
    """

    session = get_sandbox_session()

    try:
        yield session
    finally:
        session.close()


class PaginationParams:
    """
    page is 1-indexed (page=1 is the first page, not 0) since
    that's what a human filling in a query string expects.
    page_size is capped at 100 so a list endpoint can never be
    asked to return an unbounded number of rows in one response.
    """

    def __init__(
        self,
        page: int = Query(1, ge=1, description="1-indexed page number"),
        page_size: int = Query(
            20, ge=1, le=100, description="Rows per page (max 100)"
        ),
    ):
        self.page = page
        self.page_size = page_size

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size
