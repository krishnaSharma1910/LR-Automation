"""
=========================================================
Learning Report Automation

Module:
    test_graph_client.py

Purpose:
    lr/graph/client.py against a mocked Graph API (respx) - no
    real network call, no real credentials. Covers the two-call
    sequence (event POST, then the onlineMeeting id lookup by
    joinUrl), the propagation-delay case where that second call
    finds nothing yet, that a non-2xx response raises
    GraphRequestError rather than being swallowed, and the two
    attendance-retrieval calls (list reports, then one expanded
    report) that cannot be exercised live yet (still blocked on IT
    permissions) but are fully covered against a mock here.

Usage:
    pytest tests/test_graph_client.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from datetime import datetime, timezone
from urllib.parse import quote

import httpx
import pytest
import respx

from lr.graph.client import (
    GRAPH_BASE_URL,
    GraphRequestError,
    create_teams_meeting,
    get_attendance_report,
    list_attendance_reports,
)

ORGANISER = "organiser@example.com"
ORGANISER_ID = "11111111-2222-3333-4444-555555555555"
START = datetime(2026, 9, 10, 9, 30, tzinfo=timezone.utc)
END = datetime(2026, 9, 10, 10, 30, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _fake_token(monkeypatch):
    monkeypatch.setattr("lr.graph.client.get_graph_token", lambda: "fake-token")


@respx.mock
def test_create_teams_meeting_makes_two_calls_and_returns_all_four_fields():
    events_url = f"{GRAPH_BASE_URL}/users/{quote(ORGANISER)}/events"
    meetings_url = f"{GRAPH_BASE_URL}/users/{ORGANISER_ID}/onlineMeetings"

    events_route = respx.post(events_url).mock(
        return_value=httpx.Response(
            201,
            json={
                "id": "event-1",
                "iCalUId": "ical-1",
                "onlineMeeting": {"joinUrl": "https://teams.microsoft.com/l/meetup/1"},
            },
        )
    )
    meetings_route = respx.get(meetings_url).mock(
        return_value=httpx.Response(
            200, json={"value": [{"id": "online-meeting-1"}]}
        )
    )

    result = create_teams_meeting(
        organiser_upn=ORGANISER,
        organiser_id=ORGANISER_ID,
        subject="Test Webinar",
        start_utc=START,
        end_utc=END,
        webinar_title="Test Webinar Title",
    )

    assert events_route.called
    assert meetings_route.called
    assert result == {
        "graph_event_id": "event-1",
        "graph_online_meeting_id": "online-meeting-1",
        "graph_join_url": "https://teams.microsoft.com/l/meetup/1",
        "graph_ical_uid": "ical-1",
    }

    # The event body carries IST-shaped start/end, not raw UTC.
    sent_body = events_route.calls[0].request.content
    assert b"2026-09-10T15:00:00" in sent_body
    assert b"India Standard Time" in sent_body


@respx.mock
def test_online_meeting_id_stays_null_when_graph_has_not_resolved_it_yet():
    respx.post(f"{GRAPH_BASE_URL}/users/{quote(ORGANISER)}/events").mock(
        return_value=httpx.Response(
            201,
            json={
                "id": "event-2",
                "iCalUId": "ical-2",
                "onlineMeeting": {"joinUrl": "https://teams.microsoft.com/l/meetup/2"},
            },
        )
    )
    respx.get(f"{GRAPH_BASE_URL}/users/{ORGANISER_ID}/onlineMeetings").mock(
        return_value=httpx.Response(200, json={"value": []})
    )

    result = create_teams_meeting(
        organiser_upn=ORGANISER,
        organiser_id=ORGANISER_ID,
        subject="Test Webinar",
        start_utc=START,
        end_utc=END,
        webinar_title=None,
    )

    assert result["graph_event_id"] == "event-2"
    assert result["graph_online_meeting_id"] is None
    assert result["graph_join_url"] == "https://teams.microsoft.com/l/meetup/2"


@respx.mock
def test_a_failed_event_creation_raises_graph_request_error():
    respx.post(f"{GRAPH_BASE_URL}/users/{quote(ORGANISER)}/events").mock(
        return_value=httpx.Response(403, json={"error": {"message": "Forbidden"}})
    )

    with pytest.raises(GraphRequestError) as exc_info:
        create_teams_meeting(
            organiser_upn=ORGANISER,
            organiser_id=ORGANISER_ID,
            subject="Test Webinar",
            start_utc=START,
            end_utc=END,
            webinar_title=None,
        )

    assert exc_info.value.status_code == 403


ONLINE_MEETING_ID = "MSo123abc"


@respx.mock
def test_list_attendance_reports_returns_the_value_array():
    url = (
        f"{GRAPH_BASE_URL}/users/{ORGANISER_ID}/onlineMeetings/"
        f"{ONLINE_MEETING_ID}/attendanceReports"
    )
    respx.get(url).mock(
        return_value=httpx.Response(
            200,
            json={"value": [{"id": "report-1"}, {"id": "report-2"}]},
        )
    )

    reports = list_attendance_reports(ORGANISER_ID, ONLINE_MEETING_ID)

    assert [r["id"] for r in reports] == ["report-1", "report-2"]


@respx.mock
def test_list_attendance_reports_empty_value_returns_empty_list():
    url = (
        f"{GRAPH_BASE_URL}/users/{ORGANISER_ID}/onlineMeetings/"
        f"{ONLINE_MEETING_ID}/attendanceReports"
    )
    respx.get(url).mock(return_value=httpx.Response(200, json={"value": []}))

    assert list_attendance_reports(ORGANISER_ID, ONLINE_MEETING_ID) == []


@respx.mock
def test_get_attendance_report_expands_attendance_records():
    url = (
        f"{GRAPH_BASE_URL}/users/{ORGANISER_ID}/onlineMeetings/"
        f"{ONLINE_MEETING_ID}/attendanceReports/report-1"
    )
    route = respx.get(url).mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "report-1",
                "attendanceRecords": [
                    {"emailAddress": "jane@example.com", "totalAttendanceInSeconds": 1800}
                ],
            },
        )
    )

    report = get_attendance_report(ORGANISER_ID, ONLINE_MEETING_ID, "report-1")

    assert route.called
    assert route.calls[0].request.url.params["$expand"] == "attendanceRecords"
    assert report["attendanceRecords"][0]["emailAddress"] == "jane@example.com"


@respx.mock
def test_attendance_calls_raise_graph_request_error_on_403():
    """The exact response IT's missing grant produces today - both
    the permission and the per-organiser policy are still unblocked
    asks, so this is the expected failure mode, not a bug."""

    url = (
        f"{GRAPH_BASE_URL}/users/{ORGANISER_ID}/onlineMeetings/"
        f"{ONLINE_MEETING_ID}/attendanceReports"
    )
    respx.get(url).mock(
        return_value=httpx.Response(403, json={"error": {"message": "Forbidden"}})
    )

    with pytest.raises(GraphRequestError) as exc_info:
        list_attendance_reports(ORGANISER_ID, ONLINE_MEETING_ID)

    assert exc_info.value.status_code == 403
