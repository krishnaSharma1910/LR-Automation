from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class AttendanceRecordOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    participant_id: int
    participant_name: str
    participant_email: str
    company_name: str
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

    # The true observed duration - see AttendanceRecord.raw_minutes
    # in lr/db/models.py for why this can exceed reported_minutes.
    raw_minutes: int

    # What the report actually shows: raw_minutes capped at the
    # technology's policy limit, via CompanyReport.apply_cap() -
    # the same function the Excel/DB write path uses, so this
    # can never disagree with what's in the workbook.
    reported_minutes: int

    # False for historical records backfilled before raw/capped
    # tracking existed, where raw_minutes actually holds the
    # already-capped value rather than a true raw total - see
    # lr/db/models.py and lr/db/backfill.py.
    raw_minutes_is_exact: bool

    status: str
    is_corrected: bool
    updated_at: datetime
