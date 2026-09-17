from pydantic import BaseModel


class AttendanceFetchOut(BaseModel):
    session_id: int
    reports_fetched: int
    report_ids: list[str]


class AttendanceReconciliationOut(BaseModel):
    reports_used: list[str]
    raw_records: int
    unique_participants: int
    registered_participants: int
    matched_participants: int
    absent_participants: int
    unregistered_attendees: int
    ignored_unregistered: int
    email_match_suggestions: int
    still_unmatched_after_email: int
    name_match_suggestions: int
    still_unmatched_after_name: int
