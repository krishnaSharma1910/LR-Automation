"""
=========================================================
Learning Report Automation

Module:
    client.py

Purpose:
    Creates a Teams meeting via Microsoft Graph for
    lr/api/services/graph_meeting_service.py. This is the only
    thing this module does - attendance retrieval is spec-only
    for now (ARCHITECTURE_CONTRACT.md), not built here.

    Two Graph calls, not one: POST /events (with
    isOnlineMeeting=true) returns a joinUrl but not the Teams
    onlineMeeting resource id that attendance retrieval will
    later need - that id only comes back from a follow-up GET
    filtered on the joinUrl it just returned.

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


def _resolve_online_meeting_id(organiser_upn: str, join_url: str) -> str | None:
    """The event POST response has no onlineMeeting.id - only Graph's
    dedicated onlineMeetings collection does, filtered by the
    joinUrl the event just returned. None if Graph has no matching
    onlineMeeting yet (observed as a brief propagation delay, not a
    failure) - the caller stores what it has rather than blocking
    meeting creation on a value only attendance retrieval needs."""

    url = f"{GRAPH_BASE_URL}/users/{quote(organiser_upn)}/onlineMeetings"
    result = _get(url, params={"$filter": f"JoinWebUrl eq '{join_url}'"})
    meetings = result.get("value") or []
    return meetings[0]["id"] if meetings else None


def create_teams_meeting(
    organiser_upn: str,
    subject: str,
    start_utc: datetime,
    end_utc: datetime,
    webinar_title: str | None,
) -> dict:
    """Returns {"graph_event_id", "graph_online_meeting_id",
    "graph_join_url", "graph_ical_uid"}."""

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
    online_meeting_id = _resolve_online_meeting_id(organiser_upn, join_url)

    return {
        "graph_event_id": event["id"],
        "graph_online_meeting_id": online_meeting_id,
        "graph_join_url": join_url,
        "graph_ical_uid": event["iCalUId"],
    }
