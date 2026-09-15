"""
The staging seed's refusals (lr/db/send_engine_staging_seed.py).
Nothing here writes: the only database check runs against the
local database, which holds the real roster and so must be refused.
"""

from lr.db.send_engine_staging_seed import (
    foreign_participant_count,
    validate_seed,
)
from lr.db.session import get_session

GROUP_REF = "0e5a3f4c-7b1d-4c2e-9f80-aa11bb22cc33"


def _seed(**overrides) -> dict:
    seed = {
        "groups": [{"external_ref": GROUP_REF, "name": "Test group", "type": 100000000}],
        "participants": [{
            "name": "Test person", "email": "someone+wwrt1@example-test.com",
            "company": "Test company", "is_spoc": False, "groups": [GROUP_REF],
        }],
    }
    seed.update(overrides)
    return seed


def test_a_well_formed_seed_passes():
    assert validate_seed(_seed()) == []


def test_every_problem_is_reported_at_once():
    seed = _seed(
        groups=[{"external_ref": "not-a-guid", "name": "", "type": 7}],
        participants=[{
            "name": "", "email": "nope", "company": "",
            "is_spoc": "no", "groups": ["11111111-1111-4111-8111-111111111111"],
        }],
    )
    errors = validate_seed(seed)
    assert len(errors) == 8, errors


def test_a_database_holding_the_real_roster_is_refused():
    session = get_session()
    try:
        allowed = {"someone+wwrt1@example-test.com"}
        assert foreign_participant_count(session, allowed) > 0
    finally:
        session.close()
