"""
=========================================================
Learning Report Automation

Module:
    test_roster_sync_dual_role.py

Purpose:
    A person the master file tags SPOC but who is also enrolled in
    a numbered phase is a participant whose attendance counts. The
    roster sync used to store the raw SPOC tag, which undid the
    2026-09-01 fix for four such people every time it ran (last on
    2026-10-09), and their September attendance was marked
    Ignored. Real sync, real ParticipantParser, sandbox only.

Usage:
    pytest tests/test_roster_sync_dual_role.py -v

Author:
    Krishna Sharma
=========================================================
"""

import csv

import pytest
from sqlalchemy import select

from lr.db import roster_sync
from lr.db.models import Company, Participant, ParticipantAuditLog
from lr.db.roster_sync import _counts_as_spoc, sync_participants
from lr.db.sandbox_seed import SEED_PARTICIPANTS, seed_sandbox
from lr.db.sandbox_session import get_sandbox_session

DUAL_ROLE = "divya.dual@aon-seed.example"
WRONGLY_SPOC = "nirmala.dual@aon-seed.example"
NEW_DUAL_ROLE = "deepa.dual@aon-seed.example"
PILOT = "pilot.spoc@aon-seed.example"
PURE_SPOC = "vidhita.khanna@aon-seed.example"


@pytest.mark.parametrize(
    "tag, phase, expected",
    [
        (True, None, True),
        (True, "Phase 2", False),
        (True, "Phase 1+2", False),
        (True, "Pilot", True),
        (False, "Phase 2", False),
        (False, None, False),
    ],
)
def test_counts_as_spoc(tag, phase, expected):
    assert _counts_as_spoc(tag, phase) is expected


@pytest.fixture
def session(tmp_path, monkeypatch):

    seed_sandbox()
    db = get_sandbox_session()
    aon = db.execute(select(Company).where(Company.name == "Aon")).scalar_one()

    db.add_all([
        Participant(name="Divya Dual", email=DUAL_ROLE, company_id=aon.id,
                    is_spoc=False, is_active=True, program_phase="Phase 1+2"),
        Participant(name="Nirmala Dual", email=WRONGLY_SPOC, company_id=aon.id,
                    is_spoc=True, is_active=True, program_phase="Phase 1+2"),
        Participant(name="Pilot Spoc", email=PILOT, company_id=aon.id,
                    is_spoc=True, is_active=True, program_phase="Pilot"),
    ])
    db.commit()

    roster = tmp_path / "Participant_Master.csv"
    with roster.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["Company", "Participant Name", "Email", "Program Phase", ""])
        for name, email, company, is_spoc, is_active, phase in SEED_PARTICIPANTS:
            if is_active:
                writer.writerow([company, name, email, phase or "", "SPOC" if is_spoc else ""])
        writer.writerow(["Aon", "Divya Dual", DUAL_ROLE, "Phase 1+2", "SPOC"])
        writer.writerow(["Aon", "Nirmala Dual", WRONGLY_SPOC, "Phase 1+2", "SPOC"])
        writer.writerow(["Aon", "Deepa Dual", NEW_DUAL_ROLE, "Phase 2", "SPOC"])
        writer.writerow(["Aon", "Pilot Spoc", PILOT, "Pilot", "SPOC"])

    monkeypatch.setattr(roster_sync, "_find_master_file", lambda: roster)

    try:
        yield db
    finally:
        db.close()


def _sync(db):
    companies = {c.name: c for c in db.execute(select(Company)).scalars()}
    return sync_participants(db, companies, changed_by="pytest")


def _is_spoc(db, email):
    db.expire_all()
    return db.execute(select(Participant.is_spoc).where(Participant.email == email)).scalar_one()


def _spoc_changes(db, email):
    participant_id = db.execute(select(Participant.id).where(Participant.email == email)).scalar_one()
    return db.execute(
        select(ParticipantAuditLog).where(
            ParticipantAuditLog.participant_id == participant_id,
            ParticipantAuditLog.field == "is_spoc",
        )
    ).scalars().all()


def test_repeated_syncs_never_turn_a_dual_role_participant_into_a_spoc(session):

    _sync(session)
    _sync(session)

    assert _is_spoc(session, DUAL_ROLE) is False
    assert _spoc_changes(session, DUAL_ROLE) == []


def test_a_dual_role_participant_stored_as_spoc_is_corrected(session):

    _sync(session)

    assert _is_spoc(session, WRONGLY_SPOC) is False
    [change] = _spoc_changes(session, WRONGLY_SPOC)
    assert (change.old_value, change.new_value) == ("True", "False")


def test_a_new_dual_role_person_is_created_as_a_participant(session):

    _sync(session)

    assert _is_spoc(session, NEW_DUAL_ROLE) is False


def test_pure_spocs_and_the_pilot_record_stay_spocs(session):

    _sync(session)
    _sync(session)

    assert _is_spoc(session, PURE_SPOC) is True
    assert _is_spoc(session, PILOT) is True
