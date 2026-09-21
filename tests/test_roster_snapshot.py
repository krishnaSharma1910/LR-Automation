"""
=========================================================
Learning Report Automation

Module:
    test_roster_snapshot.py

Purpose:
    Proves lr/db/roster_snapshot.py's capture_snapshot() behaves
    exactly as ROSTER_SNAPSHOTS.md requires, using the
    roster-snapshot sandbox exclusively (never production).
    Covers the three rules the whole feature exists for:

    - A snapshot excludes SPOCs and inactive participants.
    - Capturing twice is a no-op: the second call returns the
      exact same rows, even if the live roster changed since.
    - A frozen cycle's snapshot never reflects a LATER roster
      change (deactivation or company move) - this is the user's
      own June/July/August example: someone present in an
      earlier cycle, gone by a later one, must still show up if
      the earlier cycle's snapshot is read again.

Usage:
    pytest tests/test_roster_snapshot.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import pytest

from lr.db import write_path
from lr.db.models import Company, Participant
from lr.db.roster_snapshot import capture_snapshot, get_current_snapshot_rows
from lr.db.sandbox_seed import seed_sandbox
from lr.db.sandbox_session import get_sandbox_session


@pytest.fixture(autouse=True)
def _fresh_sandbox():
    """Every test gets a clean, freshly-seeded sandbox - snapshot
    tests mutate the roster, so state must not leak between
    tests."""
    seed_sandbox()


def _get_participant(session, email: str) -> Participant:
    return session.query(Participant).filter_by(email=email).one()


def test_snapshot_excludes_spocs_and_inactive():

    session = get_sandbox_session()

    cycle, _ = write_path.get_or_create_reporting_cycle(
        session, cohort="6", phase="2", month="June", year="2026"
    )

    snapshot = capture_snapshot(session, cycle.id)
    emails = {row.email for row in snapshot}

    # Vidhita Khanna and Divya Shetty are seeded as SPOCs; Karan
    # Malhotra and Vikram Desai are seeded inactive.
    assert "vidhita.khanna@aon-seed.example" not in emails
    assert "divya.shetty@bosch-seed.example" not in emails
    assert "karan.malhotra@aon-seed.example" not in emails
    assert "vikram.desai@cognizant-seed.example" not in emails

    assert "asha.menon@aon-seed.example" in emails

    session.close()


def test_snapshot_is_captured_once_and_never_recomputed():

    session = get_sandbox_session()

    cycle, _ = write_path.get_or_create_reporting_cycle(
        session, cohort="6", phase="2", month="June", year="2026"
    )

    first_capture = capture_snapshot(session, cycle.id)
    first_emails = sorted(row.email for row in first_capture)

    # Roster changes AFTER the cycle was first captured.
    asha = _get_participant(session, "asha.menon@aon-seed.example")
    asha.is_active = False
    session.commit()

    second_capture = capture_snapshot(session, cycle.id)
    second_emails = sorted(row.email for row in second_capture)

    assert second_emails == first_emails
    assert "asha.menon@aon-seed.example" in second_emails
    assert len(second_capture) == len(first_capture)

    session.close()


def test_earlier_cycle_snapshot_survives_a_later_dropout_and_company_move():
    """
    The user's own example: someone present in an earlier
    reporting cycle who drops out (or changes company) before a
    later cycle is captured must still appear, unchanged, if the
    earlier cycle's snapshot is read again - and must correctly
    NOT appear (or appear under their new company) in the later
    cycle's own snapshot.
    """

    session = get_sandbox_session()

    june, _ = write_path.get_or_create_reporting_cycle(
        session, cohort="6", phase="2", month="June", year="2026"
    )

    june_snapshot = capture_snapshot(session, june.id)
    june_row = next(
        row for row in june_snapshot
        if row.email == "rohit.verma@aon-seed.example"
    )
    assert june_row.company_name == "Aon"

    # Rohit drops out entirely; Meera changes company. Both happen
    # AFTER June was already captured.
    rohit = _get_participant(session, "rohit.verma@aon-seed.example")
    rohit.is_active = False

    meera = _get_participant(session, "meera.iyer@cognizant-seed.example")
    bosch_id = _get_participant(
        session, "neha.kulkarni@bosch-seed.example"
    ).company_id
    meera.company_id = bosch_id

    session.commit()

    august, _ = write_path.get_or_create_reporting_cycle(
        session, cohort="6", phase="2", month="August", year="2026"
    )
    august_snapshot = capture_snapshot(session, august.id)
    august_emails = {row.email for row in august_snapshot}

    # August correctly reflects the change going forward.
    assert "rohit.verma@aon-seed.example" not in august_emails
    august_meera = next(
        row for row in august_snapshot
        if row.email == "meera.iyer@cognizant-seed.example"
    )
    assert august_meera.company_name == "Bosch"

    # Re-reading June's ALREADY-FROZEN snapshot is untouched by
    # any of this - Rohit is still there, Meera is still under
    # her old company for that cycle.
    session.expire_all()
    june_snapshot_again = capture_snapshot(session, june.id)
    june_emails_again = {row.email for row in june_snapshot_again}

    assert "rohit.verma@aon-seed.example" in june_emails_again
    june_meera_again = next(
        row for row in june_snapshot_again
        if row.email == "meera.iyer@cognizant-seed.example"
    )
    assert june_meera_again.company_name == "Cognizant Technology Solutions"

    session.close()


def test_snapshot_is_scoped_to_the_cycles_own_phase():
    """
    A Phase-1-only enrollee must never appear in a Phase 2 cycle's
    snapshot, and a Phase-2-only enrollee must never appear in a
    Phase 1 cycle's snapshot - someone enrolled in "Phase 1+2"
    belongs on both. See lr/db/roster_snapshot.py's
    _participant_matches_cycle_phase().
    """

    session = get_sandbox_session()

    aon_id = session.query(Company).filter_by(name="Aon").one().id

    session.add_all([
        Participant(
            name="Phase One Only", email="phase-one-only@aon-seed.example",
            company_id=aon_id, is_spoc=False, is_active=True,
            program_phase="Phase 1",
        ),
        Participant(
            name="No Phase Recorded", email="no-phase@aon-seed.example",
            company_id=aon_id, is_spoc=False, is_active=True,
            program_phase=None,
        ),
    ])
    session.commit()

    phase1_cycle, _ = write_path.get_or_create_reporting_cycle(
        session, cohort="6", phase="1", month="June", year="2026"
    )
    phase1_emails = {row.email for row in capture_snapshot(session, phase1_cycle.id)}

    phase2_cycle, _ = write_path.get_or_create_reporting_cycle(
        session, cohort="6", phase="2", month="June", year="2026"
    )
    phase2_emails = {row.email for row in capture_snapshot(session, phase2_cycle.id)}

    # Phase-1-only: on the Phase 1 roster, never the Phase 2 one.
    assert "phase-one-only@aon-seed.example" in phase1_emails
    assert "phase-one-only@aon-seed.example" not in phase2_emails

    # Phase 1+2 (Priya Nair, seeded): on both.
    assert "priya.nair@aon-seed.example" in phase1_emails
    assert "priya.nair@aon-seed.example" in phase2_emails

    # Phase-2-only (Asha Menon, seeded): on Phase 2 only.
    assert "asha.menon@aon-seed.example" not in phase1_emails
    assert "asha.menon@aon-seed.example" in phase2_emails

    # No phase recorded at all: fail open, included on both -
    # a data gap to fix, not a reason to silently drop someone.
    assert "no-phase@aon-seed.example" in phase1_emails
    assert "no-phase@aon-seed.example" in phase2_emails

    session.close()


def test_snapshot_rows_sort_by_roster_order_not_by_id():
    """
    Regression test for the September 2026 reorder bug: a plain
    unordered SELECT let Postgres return roster rows in whatever
    order it felt like (id order, incidentally), silently different
    from the order everyone was used to reading off the old,
    pre-snapshot August report. roster_order pins that order
    explicitly - this proves both _company_roster_rows() (via
    capture_snapshot) and get_current_snapshot_rows() (the read
    path report generation actually uses) sort by it, id order be
    damned, with NULL sorting last.
    """

    session = get_sandbox_session()

    # Seeded id order is Asha, Rohit, Priya - assign roster_order
    # to reverse that, and leave Priya's unset (simulating a new
    # hire never captured in the legacy report this was backfilled
    # from).
    asha = _get_participant(session, "asha.menon@aon-seed.example")
    rohit = _get_participant(session, "rohit.verma@aon-seed.example")
    priya = _get_participant(session, "priya.nair@aon-seed.example")

    asha.roster_order = 1
    rohit.roster_order = 0
    priya.roster_order = None
    session.commit()

    cycle, _ = write_path.get_or_create_reporting_cycle(
        session, cohort="6", phase="2", month="June", year="2026"
    )

    captured_emails = [row.email for row in capture_snapshot(session, cycle.id)]
    aon_captured = [e for e in captured_emails if e.endswith("aon-seed.example")]

    assert aon_captured == [
        "rohit.verma@aon-seed.example",
        "asha.menon@aon-seed.example",
        "priya.nair@aon-seed.example",
    ]

    read_emails = [
        row.email for row in get_current_snapshot_rows(session, cycle.id)
    ]
    aon_read = [e for e in read_emails if e.endswith("aon-seed.example")]

    assert aon_read == aon_captured

    session.close()
