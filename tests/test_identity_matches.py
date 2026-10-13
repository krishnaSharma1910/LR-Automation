"""
=========================================================
Learning Report Automation

Module:
    test_identity_matches.py

Purpose:
    lr/db/identity_matches.py against the sandbox: approved matches
    become ReconciliationMappings, close pending review rows, are
    all-or-nothing and idempotent, and never touch attendance.

Usage:
    pytest tests/test_identity_matches.py -v

Author:
    Krishna Sharma
=========================================================
"""

import pytest
from openpyxl import Workbook
from sqlalchemy import select

from lr.db import write_path
from lr.db.identity_matches import (
    IdentityMatch,
    IdentityMatchError,
    apply_identity_matches,
    load_identity_matches,
)
from lr.db.models import AttendanceRecord, Participant, ReconciliationMapping, Technology, UnmatchedAttendee
from lr.db.sandbox_seed import seed_sandbox
from lr.db.sandbox_session import get_sandbox_session

ASHA = "asha.menon@aon-seed.example"
ROHIT = "rohit.verma@aon-seed.example"
ALIAS = "amn1kor@aon-seed.example"


@pytest.fixture(autouse=True)
def _fresh_sandbox():
    seed_sandbox()


@pytest.fixture
def session():
    session = get_sandbox_session()
    yield session
    session.close()


def _mapping(session, source):
    return session.execute(
        select(ReconciliationMapping).where(ReconciliationMapping.source_email == source)
    ).scalar_one_or_none()


def test_a_match_is_saved_and_closes_pending_review_rows(session):

    cycle, _ = write_path.get_or_create_reporting_cycle(session, "6", "2", "June", "2026")
    ai = session.query(Technology).filter_by(name="AI").one()
    session.add(UnmatchedAttendee(
        reporting_cycle_id=cycle.id, technology_id=ai.id, raw_email=ALIAS,
        raw_name="Asha M", attendance_minutes=61, classification="Needs Review",
    ))
    session.commit()

    results = apply_identity_matches(
        session, [IdentityMatch(ALIAS, ASHA, "identity review")], approved_by="Krishna", dry_run=False,
    )

    assert results[0]["outcome"] == "created"
    assert results[0]["queue_rows_closed"] == 1

    mapping = _mapping(session, ALIAS)
    asha = session.query(Participant).filter_by(email=ASHA).one()
    assert (mapping.registered_participant_id, mapping.approved_by, mapping.active) == (asha.id, "Krishna", True)

    row = session.query(UnmatchedAttendee).filter_by(raw_email=ALIAS).one()
    assert (row.review_status, row.resolved_participant_id) == ("approved", asha.id)

    # Attendance is corrected separately, with its own log.
    assert session.query(AttendanceRecord).count() == 0


def test_dry_run_writes_nothing(session):

    apply_identity_matches(session, [IdentityMatch(ALIAS, ASHA, "r")], approved_by="K")

    assert _mapping(session, ALIAS) is None


def test_reapplying_is_unchanged(session):

    apply_identity_matches(session, [IdentityMatch(ALIAS, ASHA, "r")], approved_by="K", dry_run=False)
    results = apply_identity_matches(session, [IdentityMatch(ALIAS, ASHA, "r")], approved_by="K", dry_run=False)

    assert results[0]["outcome"] == "unchanged"


@pytest.mark.parametrize(
    "bad, message",
    [
        (IdentityMatch(ALIAS, "nobody@example.com", "r"), "no participant"),
        (IdentityMatch(ROHIT, ASHA, "r"), "registered participant's email"),
    ],
)
def test_any_bad_row_stops_every_row(session, bad, message):

    with pytest.raises(IdentityMatchError, match=message):
        apply_identity_matches(
            session, [IdentityMatch("other1kor@aon-seed.example", ASHA, "r"), bad],
            approved_by="K", dry_run=False,
        )

    assert _mapping(session, "other1kor@aon-seed.example") is None


def test_an_email_already_matched_to_someone_else_is_refused(session):

    apply_identity_matches(session, [IdentityMatch(ALIAS, ROHIT, "r")], approved_by="K", dry_run=False)

    with pytest.raises(IdentityMatchError, match="different participant"):
        apply_identity_matches(session, [IdentityMatch(ALIAS, ASHA, "r")], approved_by="K", dry_run=False)


def test_load_reads_only_approved_rows(tmp_path):

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Your decision", "Joined as (email / ID)", "Participant's registered email", "Decision note"])
    sheet.append(["Approve", " AMN1KOR@aon-seed.example ", ASHA, "ok by K"])
    sheet.append(["Reject", "x@y.com", ROHIT, ""])
    sheet.append([None, "z@y.com", ROHIT, ""])
    path = tmp_path / "matches.xlsx"
    workbook.save(path)

    assert load_identity_matches(path) == [IdentityMatch(ALIAS, ASHA, "ok by K")]
