from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field


class TrainerOut(BaseModel):
    id: int
    name: str
    email: str
    is_internal: bool
    entra_object_id: str | None = None
    active: bool


class TrainerCreate(BaseModel):
    name: str
    email: str
    is_internal: bool = False
    entra_object_id: str | None = None


class TrainerUpdate(BaseModel):
    """Only the fields sent are changed."""

    name: str | None = None
    email: str | None = None
    is_internal: bool | None = None
    entra_object_id: str | None = None
    active: bool | None = None


class SessionSuggestion(BaseModel):
    """Read from the subject when it follows the Zoom Topic format -
    a pre-fill for the form, not saved."""

    technology_id: int | None = None
    cohort: str | None = None
    phase: str | None = None


class SessionOut(BaseModel):
    id: int
    subject: str | None = None
    webinar_title: str | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    lifecycle_status: str
    technology_id: int | None = None
    technology_name: str | None = None
    cohort: str | None = None
    phase: str | None = None
    report_month: str | None = Field(
        None, description="From starts_at in India time; null with no start time."
    )
    report_year: str | None = None
    meeting_format: Literal["lecture", "doubt_clearing"] | None = None
    trainers: list[TrainerOut] = []
    has_meeting: bool = Field(
        False, description="A Teams meeting has been created for this session."
    )
    has_online_meeting_id: bool = Field(
        False,
        description="Graph has resolved the meeting's id - attendance can't be "
        "fetched until it has.",
    )
    attendance_reports: int = 0
    attendance_fetched_at: datetime | None = None
    attendance_added_at: datetime | None = Field(
        None, description="When this session's attendance last went into its report."
    )
    suggestion: SessionSuggestion | None = None


class SessionUpdate(BaseModel):
    """Only the fields sent are changed; send null to clear one."""

    technology_id: int | None = None
    cohort: str | None = None
    phase: str | None = None
    meeting_format: Literal["lecture", "doubt_clearing"] | None = None
    trainer_ids: list[int] | None = None


class AttendanceApplyOut(BaseModel):
    session_id: int
    reporting_cycle_id: int
    report_filename: str
    batch_run_id: int
    session_date: date
    reports_used: int
    attendance_records: int = Field(
        description="Graph attendance records read, email or not."
    )
    attendees_with_email: int
    registered_participants: int
    matched_participants: int
    staff_left_out: int = Field(
        description="Foundation staff (same tenant, or an @nasscomfoundation.org "
        "address) nobody registered matched - counted, not queued."
    )
    trainers_left_out: int
    queued_for_review: int = Field(
        description="Attendees with an email waiting in the review queue."
    )
    guests_queued: int = Field(
        description="Guests with no email waiting in the review queue."
    )
    guests_credited: int = Field(
        description="Guests with no email already approved for this session, "
        "credited again."
    )
    guests_zero_minutes: int = Field(
        description="Guests with no email who attended for 0 minutes - counted only."
    )
    guests_without_identity: int = Field(
        description="Records with neither an email nor a Teams identity - counted only."
    )
    warning: str | None = None
