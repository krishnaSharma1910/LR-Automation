from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class ParticipantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: str
    company_id: int
    company_name: str
    is_spoc: bool
    is_active: bool
    program_phase: str | None
    created_at: datetime
    updated_at: datetime


class ParticipantCreateRequest(BaseModel):
    name: str = Field(min_length=1)
    email: EmailStr
    company_id: int
    is_spoc: bool = False
    program_phase: str | None = None


class ParticipantUpdateRequest(BaseModel):
    """
    All fields optional - only the ones provided get changed.
    At least one must be set (enforced in the route), otherwise
    a no-op request would still generate a confusing "nothing to
    update" response.

    No changed_by here or on the create request: the audit log's
    "who" is always the signed-in user (F7 in REVIEW_2026-09.md).
    A changed_by an older client still sends is ignored.
    """

    name: str | None = Field(default=None, min_length=1)
    email: EmailStr | None = None
    company_id: int | None = None
    is_spoc: bool | None = None
    program_phase: str | None = None


class ParticipantAuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    changed_at: datetime
    changed_by: str | None
    field: str
    old_value: str | None
    new_value: str | None
    source: str
