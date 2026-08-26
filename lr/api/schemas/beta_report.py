from pydantic import BaseModel

from lr.api.schemas.reporting_cycle import ReportingCycleOut


class BetaSkippedCompanyOut(BaseModel):
    company: str
    reason: str


class BetaUploadResultOut(BaseModel):
    reporting_cycle: ReportingCycleOut
    processed_companies: list[str]
    skipped_companies: list[BetaSkippedCompanyOut]
    matched_count: int
    unmatched_emails: list[str]


class BetaRegenerateResultOut(BaseModel):
    snapshot_participants: int
    attendance_records_applied: int
    attendance_records_skipped: int
    worksheets_touched: int
