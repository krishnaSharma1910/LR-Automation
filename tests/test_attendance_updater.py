"""
=========================================================
Learning Report Automation

Module:
    test_attendance_updater.py

Purpose:
    Minutes under a matched alias are added to the person's own
    minutes, never put in their place (2026-10 rehearsal: Rakshitha,
    June BDA, 85 own + 0 Bosch ID came out as 0).

Usage:
    pytest tests/test_attendance_updater.py -v

Author:
    Krishna Sharma
=========================================================
"""

import pandas as pd

from lr.mappers.attendance_updater import AttendanceUpdater


def _mapped(**minutes):
    return pd.DataFrame({
        "email": list(minutes),
        "attendance_minutes": list(minutes.values()),
        "attendance_status": ["Present" if m else "Absent" for m in minutes.values()],
    })


def _updates(*rows):
    return pd.DataFrame(rows, columns=["email", "attendance_minutes"])


def _minutes(df):
    return dict(zip(df["email"], df["attendance_minutes"]))


def test_a_zero_minute_alias_keeps_own_minutes():
    result = AttendanceUpdater.update(_mapped(rakshitha=85), _updates(("rakshitha", 0)))

    assert _minutes(result) == {"rakshitha": 85}
    assert result.loc[0, "attendance_status"] == "Present"


def test_alias_minutes_add_to_own_minutes():
    result = AttendanceUpdater.update(_mapped(swati=65), _updates(("swati", 26)))

    assert _minutes(result) == {"swati": 91}


def test_alias_alone_gives_its_minutes():
    result = AttendanceUpdater.update(_mapped(nisha=0), _updates(("nisha", 68)))

    assert _minutes(result) == {"nisha": 68}
    assert result.loc[0, "attendance_status"] == "Present"


def test_two_aliases_for_one_person_add_up():
    result = AttendanceUpdater.update(_mapped(asha=10), _updates(("asha", 20), ("asha", 5)))

    assert _minutes(result) == {"asha": 35}


def test_an_alias_for_someone_not_on_the_roster_is_skipped():
    result = AttendanceUpdater.update(_mapped(asha=10), _updates(("ghost", 40)))

    assert _minutes(result) == {"asha": 10}
