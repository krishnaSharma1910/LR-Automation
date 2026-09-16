"""
=========================================================
Learning Report Automation

Module:
    test_graph_timezones.py

Purpose:
    Pins lr/graph/timezones.py to the known-good reference:
    2026-09-10T09:30:00Z renders as 3:00 PM IST. Confirmed with
    Krishna: the second assertion checks ends_at's own raw UTC
    value (10:30Z = 4:00 PM IST - 5:30), not a re-reading of
    starts_at, and exists to catch a missing/wrong timeZone field
    - a regression that would look completely correct to anyone
    testing only from India.

Usage:
    pytest tests/test_graph_timezones.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from datetime import datetime, timezone

from lr.graph.timezones import to_graph_datetime_timezone


def test_to_graph_datetime_timezone_ist_and_utc_anchor():
    starts_at_utc = datetime(2026, 9, 10, 9, 30, tzinfo=timezone.utc)
    ends_at_utc = datetime(2026, 9, 10, 10, 30, tzinfo=timezone.utc)  # 3-4pm IST window

    start = to_graph_datetime_timezone(starts_at_utc)
    end = to_graph_datetime_timezone(ends_at_utc)

    assert start["dateTime"] == "2026-09-10T15:00:00"
    assert start["timeZone"] == "India Standard Time"
    assert end["dateTime"] == "2026-09-10T16:00:00"
    assert end["timeZone"] == "India Standard Time"

    # Anchors that catch a missing/wrong timeZone field: a regression
    # that emitted the raw UTC clock time instead of shifting it
    # would produce these values instead - invisible to anyone
    # eyeballing only the IST assertions above from an IST timezone,
    # since 15:00 still "looks like" a plausible afternoon time
    # either way.
    assert start["dateTime"] != "2026-09-10T09:30:00"
    assert end["dateTime"] != "2026-09-10T10:30:00"


def test_naive_input_is_treated_as_utc():
    naive = datetime(2026, 9, 10, 9, 30)
    assert to_graph_datetime_timezone(naive)["dateTime"] == "2026-09-10T15:00:00"


def test_non_utc_aware_input_is_converted_correctly():
    from datetime import timedelta

    five_hours_ahead = timezone(timedelta(hours=5))
    dt = datetime(2026, 9, 10, 14, 30, tzinfo=five_hours_ahead)  # == 09:30 UTC
    assert to_graph_datetime_timezone(dt)["dateTime"] == "2026-09-10T15:00:00"
