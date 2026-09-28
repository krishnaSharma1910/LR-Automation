from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from lr.core.option_sets import DELIVERY_METHODS, DELIVERY_STATUSES

GUID_PATTERN = (
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


def _blank_strings_to_none(data: Any, fields: frozenset[str]) -> Any:
    """
    F12 (Batch E): Stream B's flow builds every request body by
    string interpolation, so a blank Dataverse field or a
    not-yet-sent value arrives as the key present with value "" -
    never a missing key, never a JSON null. Every key stays required
    (the misnamed-field guard this contract already relies on), but
    an empty string must not have to survive type validation as a
    datetime or an int on its way to meaning "no value". Runs before
    field validation (mode="before") so "" never reaches a datetime
    or int parser at all.

    Deliberately narrow: only touches the field names the caller
    lists, and only an exact "" - a real value, however short, is
    left untouched.
    """

    if not isinstance(data, dict):
        return data

    return {
        key: (None if key in fields and value == "" else value)
        for key, value in data.items()
    }


# Module-level, not class attributes: a leading-underscore attribute
# assigned a plain value on a BaseModel subclass is auto-wrapped by
# Pydantic as a PrivateAttr, so `cls._SOME_SET` inside a classmethod
# validator would return the ModelPrivateAttr descriptor, not the set.
SESSION_BLANK_TO_NONE_FIELDS = frozenset({
    "subject", "webinar_title", "start_time_utc", "end_time_utc",
    "delivery_method",
})
DELIVERY_BLANK_TO_NONE_FIELDS = frozenset({"recipient_name", "sent_at"})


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
    """A naive value is taken as UTC - the field names say so, and
    contract D23 confirms the flow sends the raw trigger UTC value,
    not a convertTimeZone() output."""

    if value is None:
        return None

    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


class SessionCreateRequest(BaseModel):
    """
    One Campaign's session detail (contract D23). Split out of what
    was originally a single, wider delivery payload: that payload
    fires once per participant inside the flow's inner loop, so
    carrying session detail on it meant 712 identical copies and 712
    session upserts for one campaign. This is posted once per
    Campaign instead.

    It is also why the split matters beyond load: if this call
    fails, nothing has been sent yet - a bad subject or a malformed
    time surfaces before any mail exists, not after the first
    participant already has it in their inbox.

    No session_type field (contract D22): Dataverse's Campaign
    trigger omits new_sessiontype from the body entirely when it is
    null rather than sending a real value, and nothing in Postgres
    reads it yet. Do not add it back to plug that gap - see
    ScheduledSession's docstring in lr/db/models.py.

    F12 (Batch E): every key here stays required - Stream B confirmed
    the Create Session body always sends all six, built by string
    interpolation, so a blank Dataverse field arrives as "" rather
    than a missing key or a null. start_time_utc/end_time_utc are
    widened to accept null (matching scheduled_sessions.starts_at/
    ends_at, already nullable for the D23 fallback stub) so a blank
    "" - turned into None by _blank_to_none before either field is
    parsed as a datetime - can't 422. Nothing here relaxes the
    genuinely-missing-key case: deleting a key entirely still 422s
    (see test_start_and_end_are_required_on_the_session_post).
    """

    model_config = ConfigDict(extra="forbid")

    campaign_external_ref: str = Field(pattern=GUID_PATTERN)
    subject: str | None = Field(max_length=500)
    webinar_title: str | None = Field(max_length=500)
    start_time_utc: datetime | None
    end_time_utc: datetime | None
    delivery_method: int | None

    @model_validator(mode="before")
    @classmethod
    def _blank_to_none(cls, data: Any) -> Any:
        return _blank_strings_to_none(data, SESSION_BLANK_TO_NONE_FIELDS)

    @field_validator("delivery_method")
    @classmethod
    def _known_delivery_method(cls, value: int | None) -> int | None:
        if value is not None and value not in DELIVERY_METHODS:
            raise ValueError(f"must be one of {sorted(DELIVERY_METHODS)}")
        return value

    @field_validator("start_time_utc", "end_time_utc")
    @classmethod
    def _utc(cls, value: datetime | None) -> datetime | None:
        return _as_utc(value)


class SessionCreateOut(BaseModel):
    session_id: int
    external_ref: str
    lifecycle_status: str


class DeliveryLogRequest(BaseModel):
    """
    One recipient's delivery for a Campaign already posted to
    POST /send-engine/sessions (contract D23). Deliberately narrow:
    no subject, webinar_title, times, delivery_method or
    session_type - those belong to the session, posted once, not
    replayed on every one of a campaign's recipients.

    If the session POST was somehow missed, the session is found or
    created by campaign_external_ref as a bare fallback stub (only
    external_ref set) rather than rejecting the delivery outright -
    a later /sessions call for the same ref fills the stub in. This
    is a safety net, not the intended order: the flow should always
    post the session first.

    Every field is required as a key EXCEPT error_detail, and unknown
    keys are refused: a misnamed field in the flow then fails on
    staging instead of silently storing null. error_detail is the
    one deliberate exception (defaults to None) - a successful send
    has no error to report, and the flow's own spec has it "omitted
    or null" for exactly that case. Getting this distinction wrong
    for error_detail (requiring the key even for a success) is what
    422'd Stream B's Run 1: Pydantic v2 requires a field's KEY to be
    present unless it has an explicit default, regardless of whether
    its type allows None as a VALUE - `str | None` alone does not
    imply optional the way it did in Pydantic v1.

    delivery_status is the lowercase string "sent"/"failed" (contract
    D38), not a Dataverse option-set integer like delivery_method on
    the session. The distinction matters: delivery_method is relayed
    FROM Dataverse, so translating its integer at the boundary is the
    right treatment (see SessionCreateRequest). delivery_status is
    ORIGINATED by the flow itself, reporting the outcome of its own
    Graph/Outlook send - there is no Dataverse option-set encoding
    being relayed, so there is nothing to translate. Stored exactly
    as sent, in the same column that already only ever held "sent" or
    "failed" (this was previously an integer here despite the stored
    value always being the translated string - see D38).

    F12 (Batch E): recipient_name and sent_at stay required keys too -
    Stream B confirmed both loggers always send them, built the same
    way as the Create Session body. A blank "" ("no name yet", "not
    sent yet") is turned into None before either field is parsed, so
    it can't 422 as an invalid datetime, and can't be conflated with
    the genuinely-missing-key case error_detail's own default exists
    to distinguish from (see above).
    """

    model_config = ConfigDict(extra="forbid")

    campaign_external_ref: str = Field(pattern=GUID_PATTERN)
    participant_id: int
    recipient_name: str | None = Field(max_length=255)
    sent_at: datetime | None
    delivery_status: str

    @model_validator(mode="before")
    @classmethod
    def _blank_to_none(cls, data: Any) -> Any:
        return _blank_strings_to_none(data, DELIVERY_BLANK_TO_NONE_FIELDS)

    # Contract bug, not a flow bug: `str | None` alone means Pydantic
    # v2 still requires the KEY to be present (unlike v1, which
    # inferred None as the default from the type union) - only the
    # VALUE was allowed to be null. A successful send has no error to
    # report, so the flow omits this key entirely, exactly as its own
    # spec says ("omitted or null") - and every omission 422'd until
    # this default was added. See the field-by-field optionality
    # audit this incident prompted, reported alongside the fix.
    error_detail: str | None = None

    @field_validator("delivery_status")
    @classmethod
    def _known_delivery_status(cls, value: str) -> str:
        # Normalized defensively, same as an email address elsewhere
        # in this codebase - Stream B's spec already sends lowercase.
        normalized = value.strip().lower()
        if normalized not in DELIVERY_STATUSES:
            raise ValueError(f"must be one of {sorted(DELIVERY_STATUSES)}")
        return normalized

    @field_validator("sent_at")
    @classmethod
    def _utc(cls, value: datetime | None) -> datetime | None:
        return _as_utc(value)


class DeliveryLogOut(BaseModel):
    session_id: int
    recipient_id: int
    delivery_status: str
    attempt_count: int
