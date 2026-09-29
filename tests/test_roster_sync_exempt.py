"""
=========================================================
Learning Report Automation

Module:
    test_roster_sync_exempt.py

Purpose:
    roster_sync.sync_participants() must not deactivate internal
    pilot/test participants - an email on a domain in
    ROSTER_SYNC_EXEMPT_DOMAINS (default nasscomfoundation.org) -
    just because they are absent from the master roster file,
    which they never appear in by design. External participants
    absent from the roster are still deactivated, an internal
    participant who IS in the roster is updated as usual, and the
    domain match is exact and case-insensitive.

    Runs the real sync (real ParticipantParser on a real CSV)
    against the sandbox database (lr/db/sandbox_seed.py), with
    synthetic participants only.

Usage:
    pytest tests/test_roster_sync_exempt.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import csv

import pytest
from sqlalchemy import select

from lr.db import roster_sync
from lr.db.models import Company, Participant, ParticipantAuditLog
from lr.db.roster_sync import sync_participants
from lr.db.sandbox_seed import SEED_PARTICIPANTS, seed_sandbox
from lr.db.sandbox_session import get_sandbox_session

# Spelled out rather than imported, so this module still collects
# (and its tests fail individually) on code without the setting.
ENV = "ROSTER_SYNC_EXEMPT_DOMAINS"

INTERNAL_ABSENT = "pilot.tester@nasscomfoundation.org"
INTERNAL_ABSENT_UPPER = "qa.tester@NasscomFoundation.ORG"
INTERNAL_PRESENT = "roster.tester@nasscomfoundation.org"
LOOKALIKE = "spoof.tester@nasscomfoundation.org.evil.example"
SUBDOMAIN = "sub.tester@mail.nasscomfoundation.org"
EXTERNAL_ABSENT = "rohit.verma@aon-seed.example"


@pytest.fixture
def session(tmp_path, monkeypatch):
    """
    The seeded sandbox plus five extra active participants, and a
    roster CSV holding every active seeded participant except
    EXTERNAL_ABSENT, plus INTERNAL_PRESENT under a new name.
    """

    seed_sandbox()
    monkeypatch.delenv(ENV, raising=False)

    db = get_sandbox_session()

    aon = db.execute(select(Company).where(Company.name == "Aon")).scalar_one()

    for name, email in [
        ("Pilot Tester", INTERNAL_ABSENT),
        ("QA Tester", INTERNAL_ABSENT_UPPER),
        ("Roster Tester", INTERNAL_PRESENT),
        ("Spoof Tester", LOOKALIKE),
        ("Sub Tester", SUBDOMAIN),
    ]:
        db.add(Participant(
            name=name, email=email, company_id=aon.id,
            is_spoc=False, is_active=True, program_phase="Phase 2",
        ))

    db.commit()

    roster = tmp_path / "Participant_Master.csv"

    with roster.open("w", newline="") as handle:
        writer = csv.writer(handle)
        # The blank last header is the source file's unnamed SPOC-flag
        # column (see ParticipantParser.load()).
        writer.writerow(["Company", "Participant Name", "Email", "Program Phase", ""])

        for name, email, company, is_spoc, is_active, phase in SEED_PARTICIPANTS:
            if is_active and email != EXTERNAL_ABSENT:
                writer.writerow([company, name, email, phase or "", "SPOC" if is_spoc else ""])

        writer.writerow(["Aon", "Roster Tester Renamed", INTERNAL_PRESENT, "Phase 1+2", ""])

    monkeypatch.setattr(roster_sync, "_find_master_file", lambda: roster)

    try:
        yield db
    finally:
        db.close()


def _sync(db):
    companies = {c.name: c for c in db.execute(select(Company)).scalars()}
    return sync_participants(db, companies, changed_by="pytest")


def _participant(db, email):
    return db.execute(select(Participant).where(Participant.email == email)).scalar_one()


def _ids(db, *emails):
    return sorted(_participant(db, email).id for email in emails)


def test_an_internal_participant_absent_from_the_roster_stays_active(session):

    _sync(session)

    for email in (INTERNAL_ABSENT, INTERNAL_ABSENT_UPPER):
        participant = _participant(session, email)
        assert participant.is_active is True, email
        assert session.execute(
            select(ParticipantAuditLog).where(
                ParticipantAuditLog.participant_id == participant.id,
                ParticipantAuditLog.field == "is_active",
            )
        ).first() is None, email


def test_exempt_participants_are_reported_separately_in_the_summary(session):

    stats = _sync(session)

    assert stats["exempt_not_deactivated"] == 2
    assert stats["exempt_participant_ids"] == _ids(session, INTERNAL_ABSENT, INTERNAL_ABSENT_UPPER)
    # ...and not counted as deactivated.
    assert stats["deactivated"] == 3  # EXTERNAL_ABSENT, LOOKALIKE, SUBDOMAIN


def test_an_external_participant_absent_from_the_roster_is_still_deactivated(session):

    _sync(session)

    participant = _participant(session, EXTERNAL_ABSENT)
    assert participant.is_active is False

    audit = session.execute(
        select(ParticipantAuditLog).where(
            ParticipantAuditLog.participant_id == participant.id,
            ParticipantAuditLog.field == "is_active",
        )
    ).scalar_one()
    assert (audit.old_value, audit.new_value) == ("True", "False")


def test_lookalike_and_subdomain_addresses_are_not_exempt(session):

    stats = _sync(session)

    for email in (LOOKALIKE, SUBDOMAIN):
        assert _participant(session, email).is_active is False, email

    assert not set(_ids(session, LOOKALIKE, SUBDOMAIN)) & set(stats["exempt_participant_ids"])


def test_an_internal_participant_in_the_roster_is_updated_as_usual(session):

    stats = _sync(session)

    participant = _participant(session, INTERNAL_PRESENT)
    assert participant.is_active is True
    assert participant.name == "Roster Tester Renamed"
    assert participant.program_phase == "Phase 1+2"

    changed = {
        row.field: (row.old_value, row.new_value)
        for row in session.execute(
            select(ParticipantAuditLog).where(
                ParticipantAuditLog.participant_id == participant.id
            )
        ).scalars()
    }
    assert changed == {
        "name": ("Roster Tester", "Roster Tester Renamed"),
        "program_phase": ("Phase 2", "Phase 1+2"),
    }

    # Present in the roster, so it is neither exempt nor deactivated.
    assert participant.id not in stats["exempt_participant_ids"]


def test_an_inactive_internal_participant_is_left_alone(session):
    """Exemption only stops deactivation - it never reactivates
    someone deactivated by hand."""

    participant = _participant(session, INTERNAL_ABSENT)
    participant.is_active = False
    session.commit()

    stats = _sync(session)

    assert _participant(session, INTERNAL_ABSENT).is_active is False
    assert participant.id not in stats["exempt_participant_ids"]


def test_a_second_sync_changes_nothing_and_still_reports_the_exemption(session):

    _sync(session)
    stats = _sync(session)

    assert (stats["created"], stats["updated"], stats["reactivated"], stats["deactivated"]) == (0, 0, 0, 0)
    assert stats["exempt_not_deactivated"] == 2


def test_the_exempt_domains_come_from_the_setting(session, monkeypatch):

    monkeypatch.setenv(ENV, " aon-seed.example , @Example.ORG ")

    assert roster_sync.exempt_domains() == {"aon-seed.example", "example.org"}

    stats = _sync(session)

    # The default domain is no longer exempt; the configured one is.
    assert _participant(session, INTERNAL_ABSENT).is_active is False
    assert _participant(session, EXTERNAL_ABSENT).is_active is True
    assert stats["exempt_participant_ids"] == _ids(session, EXTERNAL_ABSENT)


def test_an_empty_setting_exempts_no_one(session, monkeypatch):

    monkeypatch.setenv(ENV, "")

    assert roster_sync.exempt_domains() == frozenset()

    stats = _sync(session)

    assert _participant(session, INTERNAL_ABSENT).is_active is False
    assert stats["exempt_not_deactivated"] == 0


def test_the_default_is_nasscomfoundation_org(monkeypatch):

    monkeypatch.delenv(ENV, raising=False)

    assert roster_sync.exempt_domains() == {"nasscomfoundation.org"}


@pytest.mark.parametrize("email,exempt", [
    ("pilot.tester@nasscomfoundation.org", True),
    ("pilot.tester@NASSCOMFOUNDATION.ORG", True),
    ("Pilot.Tester@NasscomFoundation.Org", True),
    ("pilot.tester@nasscomfoundation.org.evil.com", False),
    ("pilot.tester@mail.nasscomfoundation.org", False),
    ("pilot.tester@evilnasscomfoundation.org", False),
    ("nasscomfoundation.org@evil.com", False),
    ("pilot.tester@nasscomfoundation.org@evil.com", False),
    ("nasscomfoundation.org", False),
    ("", False),
    (None, False),
])
def test_domain_matching_is_exact_and_case_insensitive(email, exempt):

    assert roster_sync.is_exempt_from_deactivation(email, {"nasscomfoundation.org"}) is exempt
