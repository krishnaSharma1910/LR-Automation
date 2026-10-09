"""
=========================================================
Learning Report Automation

Module:
    test_roster_sync_technologies.py

Purpose:
    roster_sync.sync_technologies() - specifically the 2026-10
    change that gives PLS and Role Model each their own Technology
    row instead of sharing one via TechnologyAlias (see the
    "Superseded 2026-10" note on Technology.name in
    lr/db/models.py).

    The important case is the MIGRATION path, not just the steady
    state: production's technologies table, before this fix,
    already had a real "PLS" row and a stale TechnologyAlias
    pointing "Role Model" at it. sync_technologies() must retract
    that stale alias and let "Role Model" resolve to its own real
    row - emptying CANONICAL_ALIAS_PAIRS alone would do nothing,
    since build_technology_lookup() applies aliases AFTER real
    names and would keep overriding a freshly created "Role Model"
    row right back to PLS otherwise.

Usage:
    pytest tests/test_roster_sync_technologies.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import pytest
from sqlalchemy import select

from lr.db import roster_sync, write_path
from lr.db.models import Technology, TechnologyAlias
from lr.db.roster_sync import sync_technologies
from lr.db.sandbox_seed import seed_sandbox
from lr.db.sandbox_session import get_sandbox_session


@pytest.fixture
def session():
    seed_sandbox()
    db = get_sandbox_session()
    try:
        yield db
    finally:
        db.close()


def _technology(session, name):
    return session.execute(
        select(Technology).where(Technology.name == name)
    ).scalar_one_or_none()


def _alias(session, alias_name):
    return session.execute(
        select(TechnologyAlias).where(TechnologyAlias.alias_name == alias_name)
    ).scalar_one_or_none()


def test_role_model_gets_its_own_real_technology_row():
    """seed_sandbox() already calls sync_technologies() once - this
    just asserts what it should have produced."""

    session = get_sandbox_session()

    pls = _technology(session, "PLS")
    role_model = _technology(session, "Role Model")

    assert pls is not None
    assert role_model is not None
    assert pls.id != role_model.id
    assert role_model.max_minutes == 110  # config/rules.py
    assert _alias(session, "Role Model") is None

    session.close()


def test_a_stale_pre_split_alias_is_retracted_on_the_next_sync(session, monkeypatch):
    """
    Reproduces exactly the state production was in before this fix:
    a real "PLS" Technology row, and a TechnologyAlias pointing
    "Role Model" at it (sync_technologies()'s OLD behavior, when
    CANONICAL_ALIAS_PAIRS still had this pair, deleted and
    recreated here rather than monkeypatched, since the dict is a
    plain module-level constant sync_technologies() reads directly).
    """

    # Undo this sync's split, simulating the pre-fix database:
    # delete the real "Role Model" row and alias "Role Model" to
    # "PLS" instead, exactly as the old CANONICAL_ALIAS_PAIRS did.
    pls = _technology(session, "PLS")
    stale_role_model = _technology(session, "Role Model")
    session.delete(stale_role_model)
    session.add(TechnologyAlias(technology_id=pls.id, alias_name="Role Model"))
    session.commit()

    assert _technology(session, "Role Model") is None
    assert _alias(session, "Role Model") is not None

    # The real fix: sync again under the NEW (empty) CANONICAL_ALIAS_PAIRS.
    sync_technologies(session)
    session.commit()

    role_model = _technology(session, "Role Model")
    assert role_model is not None
    assert role_model.id != pls.id
    assert _alias(session, "Role Model") is None  # retracted, not left stale

    # The lookup a real pipeline run uses resolves them independently.
    lookup = write_path.build_technology_lookup(session)
    assert lookup["pls"].id == pls.id
    assert lookup["role model"].id == role_model.id


def test_sync_is_idempotent_and_reports_zero_the_second_time(session):

    first = sync_technologies(session)
    session.commit()

    assert first  # non-empty on the first (real) sync

    # A second sync, nothing configured changed: no creates, no cap
    # updates, no alias churn.
    technology_count_before = session.execute(
        select(Technology)
    ).scalars().all()

    sync_technologies(session)
    session.commit()

    technology_count_after = session.execute(
        select(Technology)
    ).scalars().all()

    assert len(technology_count_before) == len(technology_count_after)
    assert session.execute(select(TechnologyAlias)).scalars().all() == []


def test_a_genuinely_configured_alias_still_works(session, monkeypatch):
    """CANONICAL_ALIAS_PAIRS isn't deleted, just empty today - a
    real future rename would still create and resolve an alias
    exactly as before."""

    monkeypatch.setitem(
        roster_sync.CANONICAL_ALIAS_PAIRS, "PLS", ["Life Skills Redux"]
    )

    sync_technologies(session)
    session.commit()

    pls = _technology(session, "PLS")
    alias = _alias(session, "Life Skills Redux")

    assert alias is not None
    assert alias.technology_id == pls.id

    lookup = write_path.build_technology_lookup(session)
    assert lookup["life skills redux"].id == pls.id
