from pydantic import BaseModel, ConfigDict


class ReportingCycleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    cohort: str
    phase: str
    month: str
    year: str
    output_filename: str | None
