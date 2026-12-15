from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class UpdatedReport(BaseModel):
    """A report file an approve/reject just patched, so the app can
    offer it for download straight away."""

    reporting_cycle_id: int
    period: str
    output_filename: str


class ReconciliationMappingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source_email: str
    registered_participant_id: int
    registered_participant_name: str
    registered_participant_email: str
    reason: str | None
    confidence: int | None
    approved_by: str | None
    approved_at: datetime | None
    active: bool

    # Only meaningful on the response to POST /mappings/approve -
    # how many previously-pending UnmatchedAttendee rows this
    # approval just resolved (attendance backfilled, dropped from
    # the review queue), and any report files that couldn't be
    # patched automatically and still need a manual look. Absent
    # (defaults empty) on GET /mappings, which just lists existing
    # mappings.
    resolved_unmatched_count: int = 0
    excel_update_warnings: list[str] = []
    updated_reports: list[UpdatedReport] = []


class ReconciliationApproveRequest(BaseModel):
    """
    Body for approving a pending review candidate as a
    permanent mapping - the API's equivalent of what
    lr/db/write_path.py's promote_reconciliation_suggestions()
    does automatically for high-confidence username matches,
    exposed here for the lower-confidence name-based leads that
    are deliberately never auto-applied and need a human to
    confirm them.
    """

    # The address the attendee joined with. Named for no provider:
    # Teams attendance arrives through the same mapping as Zoom.
    source_email: str
    registered_participant_id: int
    reason: str | None = None
    # No approved_by: it is always the signed-in user (F7 in
    # REVIEW_2026-09.md). One an older client still sends is
    # ignored.


class UnmatchedAttendeeOut(BaseModel):
    """
    One entry in the reconciliation review queue - an attendee
    this run couldn't confidently attribute to a registered
    participant. suggested_* fields are populated only when
    NameReconciliation found a candidate above its confidence
    threshold (see lr/reconciliation/name_reconciliation.py) -
    always suggest-only, never auto-applied.
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    raw_email: str | None = Field(
        None,
        description=(
            "Null for a Teams guest who joined with no email - approve one "
            "with /pending/{id}/approve-guest, which credits that session only."
        ),
    )
    raw_name: str | None
    attendance_minutes: int
    classification: str
    reason: str | None
    technology_id: int
    technology_name: str
    # "Cyber Security 2" when the technology ran more than once
    # that month (lr/reports/session_columns.py); None when it ran
    # once and technology_name says it all.
    session_label: str | None = Field(
        None,
        description=(
            '"Cyber Security 2" when the technology ran more than once that '
            "month; null when it ran once."
        ),
    )
    reporting_cycle_id: int
    cohort: str
    phase: str
    month: str
    year: str
    suggested_participant_id: int | None
    suggested_participant_name: str | None
    suggested_participant_email: str | None
    suggested_confidence: int | None

    # "pending" / "approved" / "rejected" - see
    # UnmatchedAttendee.review_status in lr/db/models.py. This is
    # what the review_status filter on /reconciliation/pending
    # selects on.
    review_status: str

    # Only meaningful when review_status == "approved" (see
    # reconciliation_service.resolve_unmatched_for_email).
    resolved_participant_id: int | None
    resolved_participant_name: str | None
    resolved_participant_email: str | None
    resolved_at: datetime | None
    approved_by: str | None

    # Who last changed review_status via reject/reset - null for
    # rows approved through /mappings/approve (see approved_by
    # above instead).
    reviewed_by: str | None

    updated_at: datetime


class GuestApproveRequest(BaseModel):
    # approved_by is the signed-in user, never taken from the body.
    registered_participant_id: int


class ReconciliationRejectRequest(BaseModel):
    # reviewed_by is the signed-in user, never taken from the body.
    reason: str | None = None


class ReconciliationResetRequest(BaseModel):
    """No fields: reviewed_by is the signed-in user. Kept as a
    (possibly empty) body so existing clients sending {} or an
    old reviewed_by still work."""


class UnmatchedAttendeeActionOut(BaseModel):
    """
    Response for /pending/{id}/reject and /pending/{id}/reset -
    deliberately smaller than UnmatchedAttendeeOut (no suggested/
    resolved-participant lookups, which those two actions don't
    touch); `warning`, when present, flags a side effect the
    action did NOT undo (see reset_unmatched).
    """

    id: int
    raw_email: str | None = None
    review_status: str
    reviewed_by: str | None
    resolved_at: datetime | None
    warning: str | None = None
    # Reports whose file this action just patched (a "Review"
    # placeholder cleared on reject, or put back on reset).
    updated_reports: list[UpdatedReport] = []
