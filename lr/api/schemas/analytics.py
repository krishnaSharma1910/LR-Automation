from pydantic import BaseModel


class CompanyShare(BaseModel):
    label: str
    count: int


class CompanyEngagement(BaseModel):
    company_name: str
    participant_count: int
    attendance_rate: int
    total_minutes: int
    # True when this company has too few participants for its
    # rate to be meaningful - see MIN_PARTICIPANTS_FOR_RANKING.
    is_small_sample: bool


class TechnologyMinutes(BaseModel):
    technology_name: str
    total_minutes: int
    average_minutes: int
    attendee_count: int


class TopParticipant(BaseModel):
    participant_name: str
    company_name: str | None
    total_minutes: int


class CycleEngagement(BaseModel):
    label: str
    total_minutes: int


class StatusCount(BaseModel):
    status: str
    count: int


class CycleRef(BaseModel):
    id: int
    label: str


class AnalyticsOverviewOut(BaseModel):
    total_active_participants: int

    # Reporting cycles, oldest first - drives the cycle filter
    # dropdowns and the "last N cycles" trend selector.
    cycles: list[CycleRef]

    # Taught-session time only - LMS portal time is reported
    # separately below (see PORTAL_TECHNOLOGY_NAME in
    # analytics_service.py for why they aren't mixed).
    session_total_minutes: int
    average_session_minutes: int
    attendance_rate: int

    portal_total_minutes: int
    portal_attendee_count: int

    participants_by_company: list[CompanyShare]

    # How many participants attended 0 / 1-2 / 3-5 / 6+ sessions -
    # the distribution behind the averages above.
    participation_bands: list[CompanyShare]

    engagement_by_company: list[CompanyEngagement]

    # Same two charts sliced per cycle, keyed by cycle id as a
    # string. Sent up front so the cycle dropdowns filter
    # instantly instead of refetching on every change - the data
    # is small (a handful of cycles x ~10 rows each).
    minutes_by_technology_by_cycle: dict[str, list[TechnologyMinutes]]
    engagement_by_company_by_cycle: dict[str, list[CompanyEngagement]]
    minutes_by_technology: list[TechnologyMinutes]
    top_participants: list[TopParticipant]
    engagement_by_cycle: list[CycleEngagement]
    attendance_status_breakdown: list[StatusCount]
