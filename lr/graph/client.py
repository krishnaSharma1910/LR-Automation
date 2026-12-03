"""
=========================================================
Learning Report Automation

Module:
    client.py

Purpose:
    Microsoft Graph calls for lr/api/services/graph_meeting_service.py
    (meeting creation) and lr/api/services/graph_attendance_service.py
    (attendance retrieval).

    Meeting creation is two Graph calls, not one: POST /events (with
    isOnlineMeeting=true) returns a joinUrl but not the Teams
    onlineMeeting resource id that attendance retrieval needs - that
    id only comes back from a follow-up GET filtered on the joinUrl
    it just returned.

    Attendance retrieval is also two calls: list a meeting's
    attendanceReports (there can be more than one, e.g. a reconvened
    session), then fetch one report with $expand=attendanceRecords for
    the actual per-participant data. Both need
    OnlineMeetingArtifact.Read.All (application permission, admin
    consent) AND a per-organiser Teams application access policy.

    Every /onlineMeetings path takes the organiser's Entra object ID,
    not their UPN - see lr/graph/organiser.py.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from datetime import datetime
from urllib.parse import quote

import httpx

from lr.graph.auth import get_graph_token
from lr.graph.timezones import to_graph_datetime_timezone

GRAPH_BASE_URL = "https://graph.microsoft.com/v1.0"
REQUEST_TIMEOUT_SECONDS = 30


class GraphRequestError(Exception):
    """A Graph call returned a non-2xx response. Carries the status
    code and response body so the caller can log something
    actionable instead of a bare exception message."""

    def __init__(self, method: str, url: str, response: httpx.Response):
        self.status_code = response.status_code
        self.response_body = response.text
        super().__init__(
            f"{method} {url} -> {response.status_code}: {response.text}"
        )


def _headers() -> dict:
    return {
        "Authorization": f"Bearer {get_graph_token()}",
        "Content-Type": "application/json",
    }


def _get(url: str, params: dict | None = None) -> dict:
    response = httpx.get(
        url, headers=_headers(), params=params, timeout=REQUEST_TIMEOUT_SECONDS
    )
    if response.is_error:
        raise GraphRequestError("GET", url, response)
    return response.json()


def _post(url: str, json: dict) -> dict:
    response = httpx.post(
        url, headers=_headers(), json=json, timeout=REQUEST_TIMEOUT_SECONDS
    )
    if response.is_error:
        raise GraphRequestError("POST", url, response)
    return response.json()


def _resolve_online_meeting_id(organiser_id: str, join_url: str) -> str | None:
    """The event POST response has no onlineMeeting.id - only Graph's
    dedicated onlineMeetings collection does, filtered by the
    joinUrl the event just returned. None if Graph has no matching
    onlineMeeting yet (observed as a brief propagation delay, not a
    failure) - the caller stores what it has rather than blocking
    meeting creation on a value only attendance retrieval needs."""

    url = f"{GRAPH_BASE_URL}/users/{quote(organiser_id)}/onlineMeetings"
    result = _get(url, params={"$filter": f"JoinWebUrl eq '{join_url}'"})
    meetings = result.get("value") or []
    return meetings[0]["id"] if meetings else None


def create_teams_meeting(
    organiser_upn: str,
    organiser_id: str,
    subject: str,
    start_utc: datetime,
    end_utc: datetime,
    webinar_title: str | None,
) -> dict:
    """Returns {"graph_event_id", "graph_online_meeting_id",
    "graph_join_url", "graph_ical_uid"}. The event is created under
    the UPN; the onlineMeeting lookup needs the object ID (see
    lr/graph/organiser.py)."""

    event_body = {
        "subject": subject,
        "start": to_graph_datetime_timezone(start_utc),
        "end": to_graph_datetime_timezone(end_utc),
        "isOnlineMeeting": True,
        "onlineMeetingProvider": "teamsForBusiness",
    }
    if webinar_title:
        event_body["body"] = {"contentType": "text", "content": webinar_title}

    event = _post(
        f"{GRAPH_BASE_URL}/users/{quote(organiser_upn)}/events", event_body
    )

    join_url = event["onlineMeeting"]["joinUrl"]
    online_meeting_id = _resolve_online_meeting_id(organiser_id, join_url)

    return {
        "graph_event_id": event["id"],
        "graph_online_meeting_id": online_meeting_id,
        "graph_join_url": join_url,
        "graph_ical_uid": event["iCalUId"],
    }


def list_attendance_reports(organiser_id: str, online_meeting_id: str) -> list[dict]:
    """Report summaries only (id, meetingStartDateTime, ...) - a
    meeting can have more than one report, so this is always a list,
    never a single fetch."""

    url = (
        f"{GRAPH_BASE_URL}/users/{quote(organiser_id)}/onlineMeetings/"
        f"{quote(online_meeting_id)}/attendanceReports"
    )
    return _get(url).get("value") or []


def get_attendance_report(
    organiser_id: str, online_meeting_id: str, report_id: str
) -> dict:
    """One report, expanded to its per-participant attendanceRecords -
    the shape TeamsParser.load() consumes (lr/parsers/teams_parser.py)."""

    url = (
        f"{GRAPH_BASE_URL}/users/{quote(organiser_id)}/onlineMeetings/"
        f"{quote(online_meeting_id)}/attendanceReports/{quote(report_id)}"
    )
    return _get(url, params={"$expand": "attendanceRecords"})
