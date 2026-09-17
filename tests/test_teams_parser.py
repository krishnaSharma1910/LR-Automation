"""
=========================================================
Learning Report Automation

Module:
    test_teams_parser.py

Purpose:
    TeamsParser.load() against the exact column contract
    AttendanceMapper/DuplicateHandler/NameReconciliation all key on
    literally (ZOOM_COLUMNS) - see lr/parsers/teams_parser.py.

Usage:
    pytest tests/test_teams_parser.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from config.schema import ZOOM_COLUMNS
from lr.parsers.teams_parser import TeamsParser


def _record(email, minutes_seconds, name="Jane Doe", intervals=None):
    return {
        "emailAddress": email,
        "identity": {"displayName": name},
        "totalAttendanceInSeconds": minutes_seconds,
        "attendanceIntervals": intervals or [],
    }


def test_columns_match_zoom_parser_exactly():
    raw_response = {"attendanceRecords": [_record("jane@example.com", 1800)]}
    df = TeamsParser.load(raw_response)
    assert list(df.columns) == list(ZOOM_COLUMNS.values())


def test_seconds_convert_to_whole_minutes():
    raw_response = {"attendanceRecords": [_record("jane@example.com", 1800)]}
    df = TeamsParser.load(raw_response)
    assert df.iloc[0][ZOOM_COLUMNS["minutes"]] == 30
    assert df[ZOOM_COLUMNS["minutes"]].dtype.kind == "i"


def test_email_is_lowercased_and_stripped():
    raw_response = {"attendanceRecords": [_record("  Jane@Example.COM  ", 60)]}
    df = TeamsParser.load(raw_response)
    assert df.iloc[0][ZOOM_COLUMNS["email"]] == "jane@example.com"


def test_anonymous_join_with_no_email_is_dropped():
    raw_response = {
        "attendanceRecords": [
            _record("jane@example.com", 60),
            {
                "emailAddress": None,
                "identity": {"displayName": "Anonymous Guest"},
                "totalAttendanceInSeconds": 120,
                "attendanceIntervals": [],
            },
        ]
    }
    df = TeamsParser.load(raw_response)
    assert len(df) == 1
    assert df.iloc[0][ZOOM_COLUMNS["email"]] == "jane@example.com"


def test_join_and_leave_are_earliest_and_latest_across_intervals():
    raw_response = {
        "attendanceRecords": [
            _record(
                "jane@example.com", 1800,
                intervals=[
                    {"joinDateTime": "2026-09-10T09:35:00Z", "leaveDateTime": "2026-09-10T09:50:00Z"},
                    {"joinDateTime": "2026-09-10T09:55:00Z", "leaveDateTime": "2026-09-10T10:05:00Z"},
                ],
            )
        ]
    }
    df = TeamsParser.load(raw_response)
    assert df.iloc[0][ZOOM_COLUMNS["join_time"]] == "2026-09-10T09:35:00Z"
    assert df.iloc[0][ZOOM_COLUMNS["leave_time"]] == "2026-09-10T10:05:00Z"


def test_no_intervals_leaves_join_and_leave_null():
    raw_response = {"attendanceRecords": [_record("jane@example.com", 60)]}
    df = TeamsParser.load(raw_response)
    assert df.iloc[0][ZOOM_COLUMNS["join_time"]] is None
    assert df.iloc[0][ZOOM_COLUMNS["leave_time"]] is None


def test_empty_attendance_records_returns_empty_frame_with_correct_columns():
    df = TeamsParser.load({"attendanceRecords": []})
    assert df.empty
    assert list(df.columns) == list(ZOOM_COLUMNS.values())


def test_missing_attendance_records_key_is_treated_as_empty():
    df = TeamsParser.load({})
    assert df.empty
