from pydantic import BaseModel


class MeetingOut(BaseModel):
    session_id: int
    graph_event_id: str
    graph_online_meeting_id: str | None
    graph_join_url: str
    graph_ical_uid: str
    created: bool
