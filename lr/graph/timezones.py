"""
=========================================================
Learning Report Automation

Module:
    timezones.py

Purpose:
    Shapes a stored UTC timestamp the way Microsoft Graph's
    event API wants it: a naive local clock time plus a
    separate zone name, not a UTC ISO string with an offset.

    Graph's timeZone field takes WINDOWS time zone names, not
    IANA ones - "Asia/Kolkata" (what ScheduledSession.timezone
    already stores) is not a valid value there. The literal
    below, "India Standard Time", is the correct one. Do not
    forward ScheduledSession.timezone into this field directly
    - it would either be rejected or silently misinterpreted.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from datetime import datetime

from lr.core.timezones import to_ist

GRAPH_IST_TIMEZONE_NAME = "India Standard Time"


def to_graph_datetime_timezone(dt_utc: datetime) -> dict:
    ist = to_ist(dt_utc).replace(tzinfo=None)

    return {
        "dateTime": ist.isoformat(timespec="seconds"),
        "timeZone": GRAPH_IST_TIMEZONE_NAME,
    }
