from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ReconciliationMappingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    zoom_email: str
    registered_participant_id: int
    registered_participant_name: str
    registered_participant_email: str
    reason: str | None
    confidence: int | None
    approved_by: str | None
    approved_at: datetime | None
    active: bool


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

    zoom_email: str
    registered_participant_id: int
    reason: str | None = None
    approved_by: str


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
    raw_email: str
    raw_name: str | None
    attendance_minutes: int
    classification: str
    reason: str | None
    technology_id: int
    technology_name: str
    reporting_cycle_id: int
    cohort: str
    phase: str
    month: str
    year: str
    suggested_participant_id: int | None
    suggested_participant_name: str | None
    suggested_participant_email: str | None
    suggested_confidence: int | None
    updated_at: datetime
