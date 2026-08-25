from datetime import datetime

from pydantic import BaseModel, ConfigDict

from lr.api.schemas.reporting_cycle import ReportingCycleOut


class BatchRunFileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    file_name: str
    detected_type: str
    status: str
    detail: str | None
    reporting_cycle_id: int | None
    technology_id: int | None
    detected_label: str | None
    processed_at: datetime


class BatchRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    folder_path: str
    started_at: datetime
    completed_at: datetime | None
    status: str


class BatchRunDetailOut(BatchRunOut):
    files: list[BatchRunFileOut]


class FileProcessResultOut(BaseModel):
    file_name: str
    detected_type: str
    status: str
    detail: str | None
    output_path: str | None


class BatchFileResultOut(BaseModel):
    """
    One file's outcome within a multi-file upload - looser than
    FileProcessResultOut because it can also represent a file
    rejected before processing even started (unsupported type).
    """

    file: str
    status: str
    detail: str | None = None


class BatchUploadResultOut(BaseModel):
    results: list[BatchFileResultOut]
    succeeded: int
    needs_attention: int

    # Every reporting cycle this upload actually wrote to, so the
    # frontend can offer a direct download right after processing
    # instead of sending the user to the Reports page to find it.
    reporting_cycles: list[ReportingCycleOut] = []
