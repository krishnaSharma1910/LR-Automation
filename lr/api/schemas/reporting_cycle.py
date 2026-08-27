from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ReportingCycleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    cohort: str
    phase: str
    month: str
    year: str
    output_filename: str | None

    # "none" (grandfathered/never captured) / "frozen" (valid,
    # in use) / "invalidated" (reset, awaiting a replacement) -
    # see lr/db/roster_snapshot.py for the full lifecycle.
    snapshot_status: str
    snapshot_version: int | None
    snapshot_participant_count: int


class ReportingCycleSnapshotEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    event_type: str
    snapshot_version: int
    actor: str
    reason: str | None
    participant_count: int
    created_at: datetime


class SnapshotResetRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


class SnapshotReplacementResultOut(BaseModel):
    snapshot_version: int
    participant_count: int


class RegenerateResultOut(BaseModel):
    snapshot_participants: int
    attendance_records_applied: int
    attendance_records_skipped: int
    worksheets_touched: int
