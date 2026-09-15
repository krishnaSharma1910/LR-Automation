from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, Field, field_validator

from lr.core.option_sets import (
    DELIVERY_METHODS,
    DELIVERY_STATUS_FROM_DATAVERSE,
    SESSION_TYPES,
)

GUID_PATTERN = (
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


class RecipientOut(BaseModel):
    """
    Exactly what the send engine reads, and nothing speculative:
    Stream B confirmed the flow uses one participant field
    (new_email). name and id identify the row; is_spoc lets the
    caller see what include_spocs did.
    """

    id: int
    name: str
    email: str
    is_spoc: bool


def _as_utc(value: datetime | None) -> datetime | None:
    """A naive value is taken as UTC - the field names say so."""

    if value is None:
        return None

    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


class DeliveryLogRequest(BaseModel):
    """
    One recipient's delivery, reported by the send engine for a
    Dataverse Campaign (contract D17). The session is found or
    created by campaign_external_ref, so a Campaign with no Postgres
    row yet still lands in scheduled_sessions.

    Every field is required as a key, even where null is allowed,
    and unknown keys are refused: a misnamed field in the flow then
    fails on staging instead of silently storing null.

    Option-set fields take the Dataverse integers verbatim.
    """

    model_config = ConfigDict(extra="forbid")

    campaign_external_ref: str = Field(pattern=GUID_PATTERN)
    subject: str | None = Field(max_length=500)
    webinar_title: str | None = Field(max_length=500)
    start_time_utc: datetime
    end_time_utc: datetime
    session_type: int
    delivery_method: int | None
    participant_id: int
    recipient_name: str | None = Field(max_length=255)
    sent_at: datetime | None
    delivery_status: int
    error_detail: str | None

    @field_validator("session_type")
    @classmethod
    def _known_session_type(cls, value: int) -> int:
        if value not in SESSION_TYPES:
            raise ValueError(f"must be one of {sorted(SESSION_TYPES)}")
        return value

    @field_validator("delivery_method")
    @classmethod
    def _known_delivery_method(cls, value: int | None) -> int | None:
        if value is not None and value not in DELIVERY_METHODS:
            raise ValueError(f"must be one of {sorted(DELIVERY_METHODS)}")
        return value

    @field_validator("delivery_status")
    @classmethod
    def _known_delivery_status(cls, value: int) -> int:
        if value not in DELIVERY_STATUS_FROM_DATAVERSE:
            raise ValueError(
                f"must be one of {sorted(DELIVERY_STATUS_FROM_DATAVERSE)}"
            )
        return value

    @field_validator("start_time_utc", "end_time_utc", "sent_at")
    @classmethod
    def _utc(cls, value: datetime | None) -> datetime | None:
        return _as_utc(value)


class DeliveryLogOut(BaseModel):
    session_id: int
    recipient_id: int
    delivery_status: str
    attempt_count: int
