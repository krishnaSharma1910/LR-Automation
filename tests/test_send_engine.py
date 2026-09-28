"""
=========================================================
Learning Report Automation

Module:
    test_send_engine.py

Purpose:
    The send engine's endpoints (lr/api/routers/send_engine.py)
    against a real database, with throwaway rows removed
    afterwards. Covers the recipient contract, the D9 safety
    guarantees, and the D22/D23 session/delivery split.

Usage:
    pytest tests/test_send_engine.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import os
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from lr.api.app import app
from lr.api.routers.send_engine import ENABLED_ENV
from lr.db import user_admin
from lr.db.models import (
    Company,
    Group,
    GroupMember,
    Participant,
    ParticipantAuditLog,
    ScheduledSession,
    SessionRecipient,
    User,
)
from lr.db.session import get_session

client = TestClient(app)

PASSWORD = "PytestSendEngineOnly123!"
ACCOUNTS = {
    "send_engine": "pytest.sendengine.engine@nasscomfoundation.org",
    "admin": "pytest.sendengine.admin@nasscomfoundation.org",
}

EMAIL_PREFIX = "pytest.sendengine."
COMPANY_NAME = "Pytest Send Engine Company"
GROUP_PREFIX = "Pytest SE "

COMPANY_GROUP_REF = "0e5a3f4c-7b1d-4c2e-9f80-aa11bb22cc33"
RETIRED_GROUP_REF = "5b9d0e2a-1c3f-4a6b-8d7e-ff00ee11dd22"
EMPTY_GROUP_REF = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
SPOC_ONLY_GROUP_REF = "2b3c4d5e-6f7a-4b8c-9d0e-1f2a3b4c5d6e"
LONELY_GROUP_REF = "3c4d5e6f-7a8b-4c9d-8e0f-1a2b3c4d5e6f"
UNKNOWN_REF = "9a8b7c6d-5e4f-4a3b-9c2d-1e0f9a8b7c6d"

CAMPAIGN_REFS = [
    f"c0000000-0000-4000-8000-{n:012d}" for n in range(1, 14)
]

EXPECTED_OPERATIONS = {
    ("GET", "/send-engine/groups/{group_id}/participants"),
    ("GET", "/send-engine/groups/by-external-ref/{external_ref}/participants"),
    ("POST", "/send-engine/sessions"),
    ("POST", "/send-engine/deliveries"),
}


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _cleanup() -> None:

    session = get_session()

    participant_ids = select(Participant.id).where(
        Participant.email.like(f"{EMAIL_PREFIX}%")
    )
    group_ids = select(Group.id).where(Group.name.like(f"{GROUP_PREFIX}%"))

    session.query(SessionRecipient).filter(
        SessionRecipient.participant_id.in_(participant_ids)
    ).delete(synchronize_session=False)
    session.query(ScheduledSession).filter(
        ScheduledSession.external_ref.in_(CAMPAIGN_REFS)
    ).delete(synchronize_session=False)
    session.query(GroupMember).filter(
        GroupMember.group_id.in_(group_ids)
    ).delete(synchronize_session=False)
    session.query(Group).filter(
        Group.name.like(f"{GROUP_PREFIX}%")
    ).delete(synchronize_session=False)
    session.query(ParticipantAuditLog).filter(
        ParticipantAuditLog.participant_id.in_(participant_ids)
    ).delete(synchronize_session=False)
    session.query(Participant).filter(
        Participant.email.like(f"{EMAIL_PREFIX}%")
    ).delete(synchronize_session=False)
    session.query(Company).filter_by(name=COMPANY_NAME).delete()
    session.query(User).filter(User.email.in_(ACCOUNTS.values())).delete(
        synchronize_session=False
    )

    session.commit()
    session.close()


@pytest.fixture(scope="module")
def world():

    _cleanup()
    previous_switch = os.environ.get(ENABLED_ENV)
    os.environ[ENABLED_ENV] = "true"

    try:
        session = get_session()

        company = Company(name=COMPANY_NAME, worksheet_name="Pytest Send Engine")
        session.add(company)
        session.flush()

        def person(key, is_spoc=False, is_active=True):
            participant = Participant(
                company_id=company.id,
                name=f"Pytest SE {key}",
                email=f"{EMAIL_PREFIX}{key}@example-test.com",
                is_spoc=is_spoc,
                is_active=is_active,
            )
            session.add(participant)
            return participant

        regular = person("regular")
        spoc = person("spoc", is_spoc=True)
        inactive = person("inactive", is_active=False)
        cohort_only = person("cohort")
        session.flush()

        company_group = Group(
            name=f"{GROUP_PREFIX}Company", type=100000000,
            external_system="dataverse", external_ref=COMPANY_GROUP_REF,
        )
        cohort = Group(name=f"{GROUP_PREFIX}Cohort", type=100000001)
        retired = Group(
            name=f"{GROUP_PREFIX}Retired", type=100000002, active=False,
            external_system="dataverse", external_ref=RETIRED_GROUP_REF,
        )
        empty = Group(
            name=f"{GROUP_PREFIX}Empty", type=100000002,
            external_system="dataverse", external_ref=EMPTY_GROUP_REF,
        )
        spoc_only = Group(
            name=f"{GROUP_PREFIX}SpocOnly", type=100000000,
            external_system="dataverse", external_ref=SPOC_ONLY_GROUP_REF,
        )
        session.add_all([company_group, cohort, retired, empty, spoc_only])
        session.flush()

        memberships = {
            company_group: [regular, spoc, inactive],
            cohort: [regular, cohort_only],
            retired: [regular],
            # empty gets no entry at all - zero members is the point.
            spoc_only: [spoc],
        }
        for group, members in memberships.items():
            for member in members:
                session.add(GroupMember(
                    group_id=group.id, participant_id=member.id, added_by="pytest"
                ))

        session.commit()

        ids = {
            "regular": regular.id, "spoc": spoc.id, "inactive": inactive.id,
            "cohort_only": cohort_only.id, "company_group": company_group.id,
            "cohort": cohort.id, "retired": retired.id,
            "empty": empty.id, "spoc_only": spoc_only.id,
            "company_id": company.id,
            "regular_email": regular.email,
        }
        session.close()

        tokens = {}
        for role, email in ACCOUNTS.items():
            session = get_session()
            _, error = user_admin.create_user(session, email, PASSWORD, role=role)
            session.close()
            assert error is None, error

            response = client.post("/auth/login", json={"email": email, "password": PASSWORD})
            assert response.status_code == 200, response.text
            tokens[role] = response.json()["access_token"]

        yield {"ids": ids, "tokens": tokens}

    finally:
        _cleanup()
        if previous_switch is None:
            os.environ.pop(ENABLED_ENV, None)
        else:
            os.environ[ENABLED_ENV] = previous_switch


def _get(world, path, role="send_engine"):
    return client.get(path, headers=_auth(world["tokens"][role]))


def _ids(response) -> set[int]:
    assert response.status_code == 200, response.text
    return {row["id"] for row in response.json()}


# ---------------------------------------------------------
# Recipients
# ---------------------------------------------------------

def test_include_spocs_has_no_default(world):
    group_id = world["ids"]["company_group"]
    assert _get(world, f"/send-engine/groups/{group_id}/participants").status_code == 422


def test_spocs_are_left_out_when_asked(world):
    ids = world["ids"]
    response = _get(world, f"/send-engine/groups/{ids['company_group']}/participants?include_spocs=false")
    assert _ids(response) == {ids["regular"]}


def test_spocs_are_returned_when_asked(world):
    """
    The roster_snapshot trap: cycle snapshots exclude SPOCs, so a
    recipient list read from them would make include_spocs=true a
    silent no-op. This proves SPOCs really come back.
    """

    ids = world["ids"]
    response = _get(world, f"/send-engine/groups/{ids['company_group']}/participants?include_spocs=true")
    assert _ids(response) == {ids["regular"], ids["spoc"]}
    assert {row["is_spoc"] for row in response.json()} == {True, False}


def test_a_deactivated_participant_is_never_a_recipient(world):
    ids = world["ids"]
    response = _get(world, f"/send-engine/groups/{ids['company_group']}/participants?include_spocs=true")
    assert ids["inactive"] not in _ids(response)


def test_response_is_exactly_the_agreed_fields(world):
    group_id = world["ids"]["company_group"]
    rows = _get(world, f"/send-engine/groups/{group_id}/participants?include_spocs=true").json()
    assert rows
    assert all(set(row) == {"id", "name", "email", "is_spoc"} for row in rows)


def test_one_participant_can_be_in_several_groups(world):
    """regular belongs to company_group (dataverse) and cohort (not
    dataverse, type=100000001) - resolvable through the dataverse
    group. cohort itself is no longer reachable by id at all after
    F8 (test_a_non_dataverse_group_is_a_404_by_id below); this test
    used to query it directly, which was the same overreach F8
    fixes, just demonstrated with a native group instead of a Deep
    Mentoring one."""
    ids = world["ids"]
    response = _get(world, f"/send-engine/groups/{ids['company_group']}/participants?include_spocs=false")
    assert ids["regular"] in _ids(response)


def test_a_non_dataverse_group_is_a_404_by_id(world):
    """F8: group_by_id only resolves Dataverse-linked groups now. A
    send_engine credential can no longer walk arbitrary ids into a
    group that has nothing to do with it - cohort here stands in for
    any native group, Deep Mentoring's included (its own groups are
    external_system='deep_mentoring', same "not dataverse" shape)."""
    ids = world["ids"]
    assert _get(world, f"/send-engine/groups/{ids['cohort']}/participants?include_spocs=true").status_code == 404


def test_unknown_and_inactive_groups_are_refused_not_empty(world):
    ids = world["ids"]
    assert _get(world, "/send-engine/groups/999999999/participants?include_spocs=true").status_code == 404
    assert _get(world, f"/send-engine/groups/{ids['retired']}/participants?include_spocs=true").status_code == 404
    assert _get(world, f"/send-engine/groups/by-external-ref/{UNKNOWN_REF}/participants?include_spocs=true").status_code == 404
    assert _get(world, f"/send-engine/groups/by-external-ref/{RETIRED_GROUP_REF}/participants?include_spocs=true").status_code == 404


def test_external_ref_resolves_the_same_group_in_any_case(world):
    ids = world["ids"]
    by_id = _get(world, f"/send-engine/groups/{ids['company_group']}/participants?include_spocs=true")
    by_ref = _get(world, f"/send-engine/groups/by-external-ref/{COMPANY_GROUP_REF.upper()}/participants?include_spocs=true")
    assert by_ref.json() == by_id.json()


def test_a_non_guid_external_ref_is_rejected(world):
    assert _get(world, "/send-engine/groups/by-external-ref/5/participants?include_spocs=true").status_code == 422


# ---------------------------------------------------------
# Empty recipient list is refused, not returned (D40)
# ---------------------------------------------------------

def test_a_group_with_no_members_is_409_by_id(world):
    group_id = world["ids"]["empty"]
    response = _get(world, f"/send-engine/groups/{group_id}/participants?include_spocs=true")
    assert response.status_code == 409


def test_a_group_with_no_members_is_409_by_external_ref(world):
    response = _get(world, f"/send-engine/groups/by-external-ref/{EMPTY_GROUP_REF}/participants?include_spocs=true")
    assert response.status_code == 409


def test_a_group_of_only_spocs_is_409_when_spocs_are_excluded(world):
    """The case a literal 'zero active members' reading would miss:
    the group has an active member, but include_spocs=false filters
    every one of them out. The response the flow would actually
    receive is still empty, so this must 409 too."""

    group_id = world["ids"]["spoc_only"]
    assert _get(world, f"/send-engine/groups/{group_id}/participants?include_spocs=false").status_code == 409


def test_the_same_group_of_only_spocs_succeeds_when_spocs_are_included(world):
    """Confirms the 409 above is genuinely about the filtered result,
    not the group itself - the same group, same membership, only the
    query parameter differs."""

    group_id = world["ids"]["spoc_only"]
    response = _get(world, f"/send-engine/groups/{group_id}/participants?include_spocs=true")
    assert _ids(response) == {world["ids"]["spoc"]}


def test_an_inactive_only_group_is_409(world):
    """A group whose only member has since been deactivated - the
    same silent-no-op risk as having no members at all. Dataverse-
    linked (F8), so this exercises the 409-empty-result path
    specifically, distinct from the 404-not-dataverse path above."""

    session = get_session()
    solo_inactive = Participant(
        company_id=world["ids"]["company_id"], name="Pytest SE solo inactive",
        email=f"{EMAIL_PREFIX}soloinactive@example-test.com", is_active=False,
    )
    session.add(solo_inactive)
    session.flush()
    lonely = Group(
        name=f"{GROUP_PREFIX}Lonely", type=100000002,
        external_system="dataverse", external_ref=LONELY_GROUP_REF,
    )
    session.add(lonely)
    session.flush()
    session.add(GroupMember(group_id=lonely.id, participant_id=solo_inactive.id, added_by="pytest"))
    session.commit()
    group_id = lonely.id
    session.close()

    assert _get(world, f"/send-engine/groups/{group_id}/participants?include_spocs=true").status_code == 409


# ---------------------------------------------------------
# D9 safety
# ---------------------------------------------------------

def test_every_read_requires_a_group():
    operations = {
        (method.upper(), path)
        for path, methods in app.openapi()["paths"].items()
        if path.startswith("/send-engine")
        for method in methods
    }

    # A new send-engine route fails this until it is added here on
    # purpose, and a read without a group can never be one of them.
    assert operations == EXPECTED_OPERATIONS

    for method, path in operations:
        if method == "GET":
            assert "{group_id}" in path or "{external_ref}" in path, path


def test_the_routes_do_not_exist_while_the_switch_is_off(world, monkeypatch):
    monkeypatch.delenv(ENABLED_ENV)
    group_id = world["ids"]["company_group"]

    assert _get(world, f"/send-engine/groups/{group_id}/participants?include_spocs=true").status_code == 404
    assert _get(world, f"/send-engine/groups/by-external-ref/{COMPANY_GROUP_REF}/participants?include_spocs=true").status_code == 404
    assert client.post(
        "/send-engine/sessions", json=_session_body(0),
        headers=_auth(world["tokens"]["send_engine"]),
    ).status_code == 404
    assert client.post(
        "/send-engine/deliveries", json=_delivery(world, 0),
        headers=_auth(world["tokens"]["send_engine"]),
    ).status_code == 404


@pytest.mark.parametrize("value", ["false", "1", "yes", ""])
def test_only_an_explicit_true_turns_the_switch_on(world, monkeypatch, value):
    monkeypatch.setenv(ENABLED_ENV, value)
    group_id = world["ids"]["company_group"]
    assert _get(world, f"/send-engine/groups/{group_id}/participants?include_spocs=true").status_code == 404


def test_staff_accounts_cannot_read_recipients(world):
    group_id = world["ids"]["company_group"]
    assert _get(world, f"/send-engine/groups/{group_id}/participants?include_spocs=true", role="admin").status_code == 403


# ---------------------------------------------------------
# Session (D23)
# ---------------------------------------------------------

def _session_body(campaign: int, **overrides) -> dict:
    body = {
        "campaign_external_ref": CAMPAIGN_REFS[campaign],
        "subject": "Pytest invitation",
        "webinar_title": "Pytest webinar",
        "start_time_utc": "2026-10-01T09:30:00Z",
        "end_time_utc": "2026-10-01T10:30:00Z",
        "delivery_method": 100000000,
    }
    body.update(overrides)
    return body


def _post_session(world, body):
    return client.post(
        "/send-engine/sessions", json=body,
        headers=_auth(world["tokens"]["send_engine"]),
    )


def test_session_type_is_not_accepted_anywhere(world):
    """D22: Dataverse omits new_sessiontype entirely; nothing here
    should ask for it, on either endpoint."""

    assert _post_session(world, _session_body(0, session_type=100000000)).status_code == 422


def test_posting_a_session_creates_it_with_no_session_type(world):

    response = _post_session(world, _session_body(1))
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["external_ref"] == CAMPAIGN_REFS[1]
    assert body["lifecycle_status"] == "scheduled"

    session = get_session()
    try:
        row = session.get(ScheduledSession, body["session_id"])
        assert row.external_system == "dataverse"
        assert row.session_type is None
        assert row.timezone == "Asia/Kolkata"
        # start/end are raw trigger UTC, not a converted value - the
        # same instant regardless of what zone the connection reports.
        assert row.starts_at == datetime(2026, 10, 1, 9, 30, tzinfo=timezone.utc)
    finally:
        session.close()


def test_reposting_a_session_updates_it_not_duplicates_it(world):

    first = _post_session(world, _session_body(1)).json()
    second = _post_session(world, _session_body(1, subject="Pytest invitation, edited"))
    assert second.status_code == 200, second.text
    assert second.json()["session_id"] == first["session_id"]

    session = get_session()
    try:
        row = session.get(ScheduledSession, first["session_id"])
        assert row.subject == "Pytest invitation, edited"
    finally:
        session.close()


def test_start_and_end_are_required_on_the_session_post(world):
    body = _session_body(0)
    del body["start_time_utc"]
    assert _post_session(world, body).status_code == 422


def test_blank_session_fields_become_null_not_a_422(world):
    """F12: Stream B's Create Session body always sends all six keys,
    built by string interpolation - a blank Dataverse field arrives
    as "" (never a missing key, never JSON null). Every key stays
    required (test_start_and_end_are_required_on_the_session_post
    above still 422s on a genuinely missing key); this proves the
    other half - present-but-blank must not 422 or 500 either."""

    response = _post_session(world, _session_body(
        11, subject="", webinar_title="", start_time_utc="",
        end_time_utc="", delivery_method="",
    ))
    assert response.status_code == 201, response.text

    session = get_session()
    try:
        row = session.get(ScheduledSession, response.json()["session_id"])
        assert row.subject is None
        assert row.webinar_title is None
        assert row.starts_at is None
        assert row.ends_at is None
        assert row.delivery_method is None
    finally:
        session.close()


# ---------------------------------------------------------
# Delivery log (D17, narrowed by D23)
# ---------------------------------------------------------

def _delivery(world, campaign: int, **overrides) -> dict:
    body = {
        "campaign_external_ref": CAMPAIGN_REFS[campaign],
        "participant_id": world["ids"]["regular"],
        "recipient_name": "Pytest SE regular",
        "sent_at": "2026-09-20T05:00:00Z",
        "delivery_status": "sent",
        "error_detail": None,
    }
    body.update(overrides)
    return body


def _post(world, body):
    return client.post(
        "/send-engine/deliveries", json=body,
        headers=_auth(world["tokens"]["send_engine"]),
    )


def _recipient_row(session, world, campaign: int, participant_id: int | None = None):
    """DeliveryLogOut doesn't return sent_at - reads the real row
    back for the tests that need to check it."""

    participant_id = participant_id or world["ids"]["regular"]
    scheduled = session.execute(
        select(ScheduledSession).where(
            ScheduledSession.external_ref == CAMPAIGN_REFS[campaign]
        )
    ).scalar_one()
    return session.execute(
        select(SessionRecipient).where(
            SessionRecipient.session_id == scheduled.id,
            SessionRecipient.participant_id == participant_id,
        )
    ).scalar_one()


def test_a_delivery_with_no_prior_session_post_creates_a_bare_stub(world):
    """D23's fallback: session detail-less, not rejected."""

    response = _post(world, _delivery(world, 2))
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["delivery_status"] == "sent"
    assert body["attempt_count"] == 1

    session = get_session()
    try:
        row = session.get(ScheduledSession, body["session_id"])
        assert row.external_system == "dataverse"
        assert row.external_ref == CAMPAIGN_REFS[2]
        assert row.subject is None
        assert row.webinar_title is None
        assert row.session_type is None
        assert row.delivery_method is None
        assert row.starts_at is None
        assert row.ends_at is None
        assert row.lifecycle_status == "scheduled"

        recipient = session.get(SessionRecipient, body["recipient_id"])
        assert recipient.recipient_email == world["ids"]["regular_email"]
    finally:
        session.close()


def test_a_late_session_post_fills_in_a_stub_created_by_a_delivery(world):
    """The out-of-order case D23 exists to make safe: a delivery that
    beat its session POST doesn't leave a permanently bare row."""

    delivery_response = _post(world, _delivery(world, 3))
    session_id = delivery_response.json()["session_id"]

    session_response = _post_session(world, _session_body(3))
    assert session_response.status_code == 200, session_response.text
    assert session_response.json()["session_id"] == session_id

    session = get_session()
    try:
        row = session.get(ScheduledSession, session_id)
        assert row.subject == "Pytest invitation"
        assert row.starts_at == datetime(2026, 10, 1, 9, 30, tzinfo=timezone.utc)
    finally:
        session.close()


def test_further_recipients_join_the_same_session(world):
    ids = world["ids"]
    _post_session(world, _session_body(4))
    first = _post(world, _delivery(world, 4)).json()
    second = _post(world, _delivery(world, 4, participant_id=ids["spoc"])).json()
    assert first["session_id"] == second["session_id"]
    assert first["recipient_id"] != second["recipient_id"]


def test_a_repeat_report_counts_the_attempt_and_never_undelivers(world):

    assert _post(world, _delivery(world, 0)).status_code == 201

    failed = _post(world, _delivery(
        world, 0, delivery_status="failed", sent_at=None, error_detail="mailbox full",
    ))
    assert failed.status_code == 200, failed.text
    assert failed.json()["attempt_count"] == 2
    assert failed.json()["delivery_status"] == "sent"

    # The row's real sent_at (from the original successful post) must
    # survive the later failed report untouched - "never undelivers"
    # means the timestamp stays too, not just the status string.
    session = get_session()
    try:
        row = _recipient_row(session, world, 0)
        assert row.sent_at is not None
    finally:
        session.close()


def test_delivery_status_is_normalized_to_lowercase(world):
    """Stream B's spec sends lowercase already; this is defensive,
    not load-bearing - same normalization style as an email address
    elsewhere in this codebase. Uses its own campaign (8) with an
    eligible participant: the inactive participant this used to
    exercise is no longer a valid send_engine recipient at all after
    F8 (see test_an_inactive_participant_delivery_is_a_404), so it
    can't stay here without conflating the two findings."""

    response = _post(world, _delivery(
        world, 8, delivery_status="SENT",
    ))
    assert response.status_code == 201, response.text
    assert response.json()["delivery_status"] == "sent"


def test_a_failure_then_a_success_records_the_success(world):
    # Its own campaign (9) with spoc - a participant/session pair
    # none of the tests around it touch, so this row has no
    # interference with their assertions. cohort_only used to serve
    # this role, but is no longer an eligible send_engine recipient
    # at all after F8 (see
    # test_a_non_dataverse_only_member_delivery_is_a_404).
    body = _delivery(world, 9, participant_id=world["ids"]["spoc"])
    _post(world, {**body, "delivery_status": "failed", "sent_at": None, "error_detail": "x" * 5000})
    retried = _post(world, body)
    assert retried.json()["delivery_status"] == "sent"
    assert retried.json()["attempt_count"] == 2


def test_an_unknown_participant_is_a_404(world):
    assert _post(world, _delivery(world, 0, participant_id=999999999)).status_code == 404


# ---------------------------------------------------------
# F8: send_engine delivery scope - active member of some
# Dataverse-linked group, not any participant id in the database
# ---------------------------------------------------------

def test_a_non_dataverse_only_member_delivery_is_a_404(world):
    """cohort_only belongs only to cohort, which has no
    external_system at all - the same "not dataverse" shape as a
    Deep Mentoring cohort. A delivery for them must be refused, not
    silently accepted for a group send_engine was never scoped to."""

    ids = world["ids"]
    assert _post(world, _delivery(world, 0, participant_id=ids["cohort_only"])).status_code == 404


def test_an_inactive_participant_delivery_is_a_404(world):
    """inactive is a real member of company_group (dataverse, active)
    but is_active=false on the participant - the same is_active gate
    list_recipients() already enforces for reads must hold for
    deliveries too."""

    ids = world["ids"]
    assert _post(world, _delivery(world, 0, participant_id=ids["inactive"])).status_code == 404


# ---------------------------------------------------------
# sent_at never records a failed attempt as delivered
# ---------------------------------------------------------

def test_a_new_failed_delivery_never_gets_a_sent_at(world):
    """The flow itself sends its own attempt-time as sent_at even on
    a failed send (it never had a real send to time) - the fix is on
    this side, not a change nobody could rely on the flow making. A
    truthy sent_at in the payload must never survive into a failed
    row."""

    response = _post(world, _delivery(
        world, 10, delivery_status="failed",
        sent_at="2026-09-28T05:00:00Z", error_detail="mailbox full",
    ))
    assert response.status_code == 201, response.text

    session = get_session()
    try:
        row = _recipient_row(session, world, 10)
        assert row.delivery_status == "failed"
        assert row.sent_at is None
    finally:
        session.close()


@pytest.mark.parametrize("overrides", [
    {"session_type": 100000000},
    {"subject": "should not be accepted here"},
    {"delivery_status": "invalid_status"},
    # The pre-D38 shape - a Dataverse integer is no longer accepted here.
    {"delivery_status": 100000000},
    {"campaign_external_ref": "not-a-guid"},
    {"unexpected_field": "x"},
])
def test_values_outside_the_contract_are_refused(world, overrides):
    assert _post(world, _delivery(world, 0, **overrides)).status_code == 422


def test_a_genuinely_required_key_is_still_caught_when_missing(world):
    """
    error_detail used to enforce this same "every key present, even
    when null" rule - wrongly, since a successful send has no error
    to report and the flow's own spec says the key is "omitted or
    null" for exactly that case (fixed: see error_detail's default
    in lr/api/schemas/send_engine.py, and
    test_error_detail_may_be_omitted_entirely below). delivery_status
    has no such reason to ever be missing - every delivery has an
    outcome - so it keeps proving a genuinely absent key still 422s,
    rather than the schema silently accepting any old omission.
    """

    body = _delivery(world, 0)
    del body["delivery_status"]
    assert _post(world, body).status_code == 422


def test_error_detail_may_be_omitted_entirely(world):
    """
    Reproduces Stream B's Run 1 failure directly: a successful
    delivery report with no error_detail key at all, exactly as the
    flow's spec describes ("omitted or null") and exactly the shape
    Dataverse itself already uses elsewhere in this contract (see
    SessionCreateRequest's docstring on session_type).

    Uses its own campaign ref (CAMPAIGN_REFS[7], not shared with any
    other test) rather than campaign 0 like the tests above it - this
    test previously only passed because
    test_a_repeat_report_counts_the_attempt_and_never_undelivers
    happens to run first in file order and already creates the
    (campaign 0, "regular") row, making this a 200 update instead of
    a 201 create. Run alone, or with the module reordered
    (pytest-randomly), it 201'd instead (F14). A dedicated ref makes
    the outcome the same regardless of execution order.
    """

    body = _delivery(world, 7)
    del body["error_detail"]
    response = _post(world, body)
    assert response.status_code == 201, response.text
    assert response.json()["delivery_status"] == "sent"


def test_blank_delivery_fields_become_null_not_a_422(world):
    """F12: both loggers always send recipient_name and sent_at as
    keys - a not-yet-available value arrives as "" rather than a
    missing key. Distinct from test_error_detail_may_be_omitted_entirely
    above: error_detail's default handles a genuinely OMITTED key;
    this is the present-but-blank case for the two fields that stay
    required."""

    response = _post(world, _delivery(
        world, 12, recipient_name="", sent_at="",
    ))
    assert response.status_code == 201, response.text

    session = get_session()
    try:
        row = _recipient_row(session, world, 12)
        assert row.recipient_name is None
        assert row.sent_at is None
    finally:
        session.close()


# ---------------------------------------------------------
# Deep Mentoring's group_id/sequence_number columns (Phase 2) don't
# interfere with the send engine's session upsert
# ---------------------------------------------------------

def test_session_upsert_is_unaffected_by_deep_mentoring_columns(world):
    """A Deep Mentoring-shaped row (group_id/sequence_number set,
    external_system/external_ref NULL) already exists when the
    ordinary external_ref upsert runs - proves the new nullable
    columns don't change create_or_update_session's behavior and the
    two kinds of row never collide."""

    session = get_session()
    dm_row = ScheduledSession(group_id=world["ids"]["cohort"], sequence_number=1)
    session.add(dm_row)
    session.commit()
    dm_row_id = dm_row.id
    session.close()

    try:
        response = _post_session(world, _session_body(5))
        assert response.status_code == 201, response.text
        new_id = response.json()["session_id"]
        assert new_id != dm_row_id

        session = get_session()
        try:
            row = session.get(ScheduledSession, new_id)
            assert row.group_id is None
            assert row.sequence_number is None

            dm_row_reloaded = session.get(ScheduledSession, dm_row_id)
            assert dm_row_reloaded.external_ref is None
            assert dm_row_reloaded.group_id == world["ids"]["cohort"]
        finally:
            session.close()
    finally:
        session = get_session()
        session.query(ScheduledSession).filter_by(id=dm_row_id).delete()
        session.commit()
        session.close()


def test_a_deep_mentoring_session_is_never_returned_by_a_send_engine_query(world):
    """external_system/external_ref stay NULL on a Deep Mentoring row
    (contract D17) - _session_by_ref()'s lookup is always keyed by a
    non-null pair, so this row can never be the one an ordinary
    Campaign external_ref POST finds or updates, however many Deep
    Mentoring sessions already exist for the same group."""

    session = get_session()
    dm_rows = [
        ScheduledSession(group_id=world["ids"]["cohort"], sequence_number=n)
        for n in range(1, 4)
    ]
    session.add_all(dm_rows)
    session.commit()
    dm_ids = [row.id for row in dm_rows]
    session.close()

    try:
        first = _post_session(world, _session_body(6))
        assert first.status_code == 201, first.text
        assert first.json()["session_id"] not in dm_ids

        # Reposting the SAME campaign ref still updates only the
        # Campaign-created row, never one of the Deep Mentoring rows.
        second = _post_session(world, _session_body(6, subject="Edited"))
        assert second.status_code == 200, second.text
        assert second.json()["session_id"] == first.json()["session_id"]
        assert second.json()["session_id"] not in dm_ids
    finally:
        session = get_session()
        session.query(ScheduledSession).filter(
            ScheduledSession.id.in_(dm_ids)
        ).delete(synchronize_session=False)
        session.commit()
        session.close()
