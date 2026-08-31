"""
=========================================================
Learning Report Automation

Module:
    test_roster_sync.py

Purpose:
    Proves lr/db/roster_sync.py's _clean_phase() treats every non-
    string input as "no phase on this row" - a real bug found in
    production: a missing phase cell reaches sync_participants()
    as a bare float('nan') (pandas re-coerces an assigned None
    back to NaN on this column; see ParticipantParser.load()'s own
    comment), and float('nan') is truthy in Python, so a plain
    `value or None` check let it through as a real value - which
    the database driver then serialized as the literal string
    "NaN" into 26 real participants' program_phase. Fixed by
    checking isinstance(value, str) instead of truthiness.

Usage:
    pytest tests/test_roster_sync.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import math

from lr.db.roster_sync import _clean_phase


def test_clean_phase_treats_nan_float_as_no_phase():
    assert _clean_phase(float("nan")) is None
    assert _clean_phase(math.nan) is None


def test_clean_phase_treats_none_and_blank_as_no_phase():
    assert _clean_phase(None) is None
    assert _clean_phase("") is None
    assert _clean_phase("   ") is None


def test_clean_phase_rejects_other_non_string_types():
    """Only ever seen as a phase value if something upstream broke
    further - still must never reach the database as a real value."""
    assert _clean_phase(1) is None
    assert _clean_phase(True) is None


def test_clean_phase_passes_through_and_strips_a_real_value():
    assert _clean_phase("Phase 1+2") == "Phase 1+2"
    assert _clean_phase("  Phase 2  ") == "Phase 2"
