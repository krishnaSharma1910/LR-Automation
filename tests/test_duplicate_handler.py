"""
=========================================================
Learning Report Automation

Module:
    test_duplicate_handler.py

Purpose:
    DuplicateHandler.aggregate() adds a person's rows together
    (leaving and rejoining is real attendance) except for the same
    connection reported twice - two rows that started and ended
    within the same minute - which counts once. Cases taken from
    the real June 2026 files.

Usage:
    pytest tests/test_duplicate_handler.py -v

Author:
    Krishna Sharma
=========================================================
"""

import pandas as pd

from config.schema import ZOOM_COLUMNS
from lr.processors.duplicate_handler import DuplicateHandler

EMAIL, NAME, MINUTES = ZOOM_COLUMNS["email"], ZOOM_COLUMNS["name"], ZOOM_COLUMNS["minutes"]
JOIN, LEAVE = ZOOM_COLUMNS["join_time"], ZOOM_COLUMNS["leave_time"]


def _rows(*rows):
    return pd.DataFrame(
        [{NAME: n, EMAIL: e, JOIN: j, LEAVE: l, MINUTES: m} for n, e, j, l, m in rows]
    )


def _minutes(df):
    aggregated, stats = DuplicateHandler.aggregate(df)
    return dict(zip(aggregated[EMAIL], aggregated[MINUTES])), stats


def test_two_devices_in_the_same_minute_count_once():
    # Elizabeth Jose, June Cloud Computing: 87 minutes, not 174.
    minutes, stats = _minutes(_rows(
        ("Elizabeth Jose", "eljose@cisco.com", "08/06/2026 11:14:14 AM", "08/06/2026 12:41:07 PM", 87),
        ("Elizabeth Jose", "eljose@cisco.com", "08/06/2026 11:14:20 AM", "08/06/2026 12:41:07 PM", 87),
    ))
    assert minutes == {"eljose@cisco.com": 87}
    assert stats["same_connection_copies"] == 1


def test_the_longer_copy_is_kept():
    minutes, _ = _minutes(_rows(
        ("A", "a@x.com", "08/06/2026 11:00:00 AM", "08/06/2026 12:00:10 PM", 60),
        ("A", "a@x.com", "08/06/2026 11:00:30 AM", "08/06/2026 12:00:50 PM", 61),
    ))
    assert minutes == {"a@x.com": 61}


def test_leaving_and_rejoining_is_added():
    # Shilpi Sajlani, June RPA: 16 + 79.
    minutes, stats = _minutes(_rows(
        ("shilpi sajlani", "shilpi@x.com", "15-06-2026 14:30", "15-06-2026 14:46", 16),
        ("shilpi sajlani", "shilpi@x.com", "15-06-2026 14:46", "15-06-2026 16:04", 79),
    ))
    assert minutes == {"shilpi@x.com": 95}
    assert stats["same_connection_copies"] == 0


def test_a_quick_reconnect_is_added():
    # Gayathri V, July RPA: 14:41-14:42 then 14:42-14:43 is one session
    # after the other, even though both times are within a minute.
    minutes, stats = _minutes(_rows(
        ("Gayathri V", "vgayathri@slb.com", "23-07-2026 14:41", "23-07-2026 14:42", 2),
        ("Gayathri V", "vgayathri@slb.com", "23-07-2026 14:42", "23-07-2026 14:43", 2),
        ("Gayathri V", "vgayathri@slb.com", "23-07-2026 14:44", "23-07-2026 15:02", 19),
    ))
    assert minutes == {"vgayathri@slb.com": 23}
    assert stats["same_connection_copies"] == 0


def test_a_partial_overlap_is_still_added():
    # Roja M P, June AI: a second device that joined a minute later and
    # left earlier is not the same connection.
    minutes, _ = _minutes(_rows(
        ("Roja M P", "rojprasa@cisco.com", "12/06/2026 11:00:32 AM", "12/06/2026 12:23:30 PM", 83),
        ("Roja M P", "rojprasa@cisco.com", "12/06/2026 11:01:49 AM", "12/06/2026 11:44:57 AM", 44),
    ))
    assert minutes == {"rojprasa@cisco.com": 127}


def test_identical_minute_resolution_rows_count_once():
    minutes, _ = _minutes(_rows(
        ("B", "b@x.com", "15-06-2026 14:30", "15-06-2026 16:04", 95),
        ("B", "b@x.com", "15-06-2026 14:30", "15-06-2026 16:04", 95),
    ))
    assert minutes == {"b@x.com": 95}


def test_different_people_at_the_same_time_are_untouched():
    minutes, _ = _minutes(_rows(
        ("C", "c@x.com", "08/06/2026 11:00:00 AM", "08/06/2026 12:00:00 PM", 60),
        ("D", "d@x.com", "08/06/2026 11:00:00 AM", "08/06/2026 12:00:00 PM", 60),
    ))
    assert minutes == {"c@x.com": 60, "d@x.com": 60}


def test_rows_without_times_are_added():
    # LMS has no join/leave columns at all.
    df = pd.DataFrame([
        {NAME: "E", EMAIL: "e@x.com", MINUTES: 23},
        {NAME: "E", EMAIL: "e@x.com", MINUTES: 64},
    ])
    minutes, stats = _minutes(df)
    assert minutes == {"e@x.com": 87}
    assert stats["same_connection_copies"] == 0


def test_teams_iso_times_and_missing_times():
    minutes, _ = _minutes(_rows(
        ("F", "f@x.com", "2026-09-10T09:35:00Z", "2026-09-10T10:05:00Z", 30),
        ("F", "f@x.com", "2026-09-10T09:35:20Z", "2026-09-10T10:05:10Z", 30),
        ("F", "f@x.com", None, None, 5),
    ))
    assert minutes == {"f@x.com": 35}
