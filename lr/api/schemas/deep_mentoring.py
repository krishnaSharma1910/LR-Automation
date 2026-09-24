"""
=========================================================
Learning Report Automation

Module:
    lr/api/schemas/deep_mentoring.py

Purpose:
    Request/response schemas for Deep Mentoring Phase 2's endpoints
    (lr/api/routers/deep_mentoring.py) - attendance upload, group
    listing, review/resolution for both review-row kinds, and the
    workbook download.

Version:
    v1.1.0

Author:
    Krishna Sharma
=========================================================
"""

from pydantic import BaseModel, ConfigDict, Field


class DeepMentoringAttendanceImportOut(BaseModel):

    session_id: int
    session_created: bool
    present: int
    attendance_created: int
    attendance_updated: int
    review_created: int
    review_existing: int
    warnings: list[str]


class DeepMentoringGroupOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    external_ref: str


class ReviewCandidateOut(BaseModel):

    candidate_name: str
    candidate_email: str
    score: float | None = None


class ReviewSessionSummaryOut(BaseModel):
    """One (group, session) bucket with at least one open
    zoom_attendee review row - lets the portal offer a picker
    instead of the reviewer ever typing a database session id."""

    session_id: int
    group_id: int
    group_name: str
    sequence_number: int
    open_count: int


class ZoomAttendeeReviewOut(BaseModel):

    id: int
    group_id: int
    group_name: str
    session_id: int
    sequence_number: int
    raw_name: str
    raw_email: str | None
    minutes: int | None
    reason: str | None
    candidates: list[ReviewCandidateOut]


class RosterLinkReviewOut(BaseModel):

    id: int
    group_id: int
    group_name: str
    raw_name: str
    raw_email: str | None
    reason: str | None
    candidates: list[ReviewCandidateOut]


class ResolveZoomAttendeeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: str = Field(pattern="^(assign|reject)$")
    assigned_email: str | None = None


class ResolveRosterLinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: str = Field(pattern="^(assign|reject)$")
    participant_email: str | None = None


class ReviewResolutionOut(BaseModel):

    id: int
    resolved_at: str
    resolved_by: str
    resolution: str
