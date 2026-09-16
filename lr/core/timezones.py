"""
=========================================================
Learning Report Automation

Module:
    timezones.py

Purpose:
    IST conversion for anything that renders a stored UTC
    timestamp for a human or an external API - Graph meeting
    creation first (lr/graph/timezones.py), invitation
    templating later. ScheduledSession.starts_at/ends_at are
    stored UTC and IST is applied only at render time (see
    lr/db/models.py) - this is that one conversion, written
    once so every renderer agrees with the others.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

# tzdata (requirements.txt) supplies the IANA database this needs -
# Python bundles no tz data on Windows, so this raises on a local
# dev machine without it even though Render's Linux container has
# system tzdata already.
IST = ZoneInfo("Asia/Kolkata")


def to_ist(dt_utc: datetime) -> datetime:
    """A naive value is taken as already UTC, matching every other
    UTC boundary in this codebase (see _as_utc in
    lr/api/schemas/send_engine.py) - never assume local time."""

    if dt_utc.tzinfo is None:
        dt_utc = dt_utc.replace(tzinfo=timezone.utc)

    return dt_utc.astimezone(IST)
