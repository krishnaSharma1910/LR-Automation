"""
=========================================================
Learning Report Automation

Module:
    test_deep_mentoring_attendance_import.py

Purpose:
    lr/deep_mentoring/attendance_import.py (Phase 2 step (b)'s
    write path) and lr/api/routers/deep_mentoring.py (the
    admin-only upload endpoint), against a real database with
    throwaway rows removed afterwards. Builds group_members/
    deep_mentoring_roster_links rows directly - the shape
    db_import.py itself writes - rather than a roster workbook,
    since attendance_import.py no longer reads one (see its
    module docstring). Uses a small synthetic Zoom export built
    under tmp_path - never the real Deep Mentoring files under
    data/deep_mentoring/, which are gitignored and contain real
    participant data.

Usage:
    pytest tests/test_deep_mentoring_attendance_import.py -v

Version:
    v1.1.0

Author:
    Krishna Sharma
=========================================================
"""

import csv
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from lr.api.app import app
from lr.api.routers.send_engine import ENABLED_ENV
from lr.db import user_admin
from lr.db.models import (
    Company,
    DeepMentoringAttendance,
    DeepMentoringReviewQueue,
    DeepMentoringRosterLink,
    DeepMentoringWarning,
    Group,
    GroupMember,
    Participant,
    ScheduledSession,
    User,
)
from lr.db.session import get_session
from lr.deep_mentoring.attendance_import import GroupNotFoundError, import_attendance

client = TestClient(app)

EMAIL_PREFIX = "pytest.dmattendance."
COMPANY_NAME = "Pytest Deep Mentoring Attendance Company"
GROUP_REF = "PYTEST-DM-ATTENDANCE-AI-01"
IMPORTED_BY = "pytest"

ZOOM_HEADERS = [
    "Name (original name)", "Email", "Total duration (minutes)", "Guest",
]


def _write_zoom_csv(path, rows):
    """rows: [(name, email, minutes, guest), ...]"""

    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(ZOOM_HEADERS)
        writer.writerows(rows)


def _cleanup() -> None:

    session = get_session()

    group_ids = select(Group.id).where(Group.external_ref == GROUP_REF)
    session_ids = select(ScheduledSession.id).where(
        ScheduledSession.group_id.in_(group_ids)
    )
    participant_ids = select(Participant.id).where(
        Participant.email.like(f"{EMAIL_PREFIX}%")
    )

    session.query(DeepMentoringAttendance).filter(
        DeepMentoringAttendance.scheduled_session_id.in_(session_ids)
    ).delete(synchronize_session=False)
    session.query(DeepMentoringWarning).filter(
        DeepMentoringWarning.group_id.in_(group_ids)
    ).delete(synchronize_session=False)
    session.query(DeepMentoringReviewQueue).filter(
        DeepMentoringReviewQueue.group_id.in_(group_ids)
    ).delete(synchronize_session=False)
    session.query(DeepMentoringRosterLink).filter(
        DeepMentoringRosterLink.group_id.in_(group_ids)
    ).delete(synchronize_session=False)
    session.query(ScheduledSession).filter(
        ScheduledSession.group_id.in_(group_ids)
    ).delete(synchronize_session=False)
    session.query(GroupMember).filter(
        GroupMember.group_id.in_(group_ids)
    ).delete(synchronize_session=False)
    session.query(Group).filter(Group.external_ref == GROUP_REF).delete(
        synchronize_session=False
    )
    session.query(Participant).filter(
        Participant.email.like(f"{EMAIL_PREFIX}%")
    ).delete(synchronize_session=False)
    session.query(Company).filter_by(name=COMPANY_NAME).delete()

    session.commit()
    session.close()


@pytest.fixture
def world(tmp_path):

    _cleanup()
    session = get_session()

    company = Company(name=COMPANY_NAME, worksheet_name="Pytest DM Attendance")
    session.add(company)
    session.flush()

    def person(key):
        participant = Participant(
            company_id=company.id, name=f"Pytest DM {key}",
            email=f"{EMAIL_PREFIX}{key}@example-test.com",
        )
        session.add(participant)
        return participant

    alice = person("alice")
    bob = person("bob")
    session.flush()

    group = Group(
        name="Pytest DM Attendance Group", type=100000001,
        external_system="deep_mentoring", external_ref=GROUP_REF,
    )
    session.add(group)
    session.flush()

    # The exact shape db_import.py itself writes - group_members
    # plus a deep_mentoring_roster_links row per member -
    # attendance_import.py reads only this, never a roster file.
    # group_members must be flushed first: the roster-link row's
    # composite FK checks against a real row, not one still pending.
    for participant in (alice, bob):
        session.add(GroupMember(
            group_id=group.id, participant_id=participant.id, added_by="pytest",
        ))
    session.flush()

    for participant in (alice, bob):
        session.add(DeepMentoringRosterLink(
            group_id=group.id, participant_id=participant.id,
            roster_email=participant.email, roster_name=participant.name,
            link_method="exact_email", link_score=100.0,
            imported_by="pytest",
        ))

    session.commit()

    ids = {
        "alice": alice.id, "alice_email": alice.email, "alice_name": alice.name,
        "bob": bob.id, "bob_email": bob.email, "bob_name": bob.name,
        "group_id": group.id, "tmp_path": tmp_path,
    }
    session.close()

    try:
        yield ids
    finally:
        _cleanup()


# =========================================================
# import_attendance() - matching + writing, no file reads
# =========================================================

def test_present_attendee_creates_attendance_row(world):

    import pandas as pd

    zoom_path = world["tmp_path"] / "zoom.csv"
    _write_zoom_csv(zoom_path, [
        (world["alice_name"], world["alice_email"], 42, "Yes"),
    ])

    db = get_session()
    result = import_attendance(
        db, world["group_id"], 1, pd.read_csv(zoom_path), "zoom.csv", IMPORTED_BY,
    )
    db.close()

    assert result["present"] == 1
    assert result["attendance_created"] == 1
    assert result["session_created"] is True

    db = get_session()
    row = db.execute(
        select(DeepMentoringAttendance).where(
            DeepMentoringAttendance.scheduled_session_id == result["session_id"],
            DeepMentoringAttendance.participant_id == world["alice"],
        )
    ).scalar_one()
    assert row.minutes == 42
    assert row.link_method == "exact_email"
    assert row.source == "zoom.csv"
    db.close()


def test_reuploading_the_same_session_updates_not_duplicates(world):

    import pandas as pd

    zoom_path_1 = world["tmp_path"] / "zoom1.csv"
    _write_zoom_csv(zoom_path_1, [
        (world["alice_name"], world["alice_email"], 10, "Yes"),
    ])
    zoom_path_2 = world["tmp_path"] / "zoom2.csv"
    _write_zoom_csv(zoom_path_2, [
        (world["alice_name"], world["alice_email"], 55, "Yes"),
    ])

    db = get_session()
    first = import_attendance(
        db, world["group_id"], 2, pd.read_csv(zoom_path_1), "zoom1.csv",
        IMPORTED_BY,
    )
    db.close()

    db = get_session()
    second = import_attendance(
        db, world["group_id"], 2, pd.read_csv(zoom_path_2), "zoom2.csv",
        IMPORTED_BY,
    )
    db.close()

    assert first["session_created"] is True
    assert first["attendance_created"] == 1
    assert second["session_created"] is False
    assert second["attendance_created"] == 0
    assert second["attendance_updated"] == 1
    assert second["session_id"] == first["session_id"]

    db = get_session()
    rows = db.execute(
        select(DeepMentoringAttendance).where(
            DeepMentoringAttendance.scheduled_session_id == first["session_id"]
        )
    ).scalars().all()
    db.close()

    assert len(rows) == 1
    assert rows[0].minutes == 55
    assert rows[0].source == "zoom2.csv"


def test_a_resolved_zoom_attendee_is_not_reasked_or_duplicated_on_reupload(world):
    """The core guarantee review_resolution.py exists for: once an
    unmatched attendee is resolved (assign or reject), re-uploading
    the same session must neither re-create the review question nor
    duplicate their attendance row."""

    import pandas as pd
    from lr.deep_mentoring.review_resolution import resolve_zoom_attendee

    zoom_path = world["tmp_path"] / "zoom.csv"
    _write_zoom_csv(zoom_path, [
        ("Ally Snarl", "", 20, "Yes"),
        (world["bob_name"], world["bob_email"], 5, "Yes"),
    ])

    db = get_session()
    first = import_attendance(
        db, world["group_id"], 6, pd.read_csv(zoom_path), "zoom.csv", IMPORTED_BY,
    )
    db.close()

    assert first["review_created"] == 1

    db = get_session()
    review_row = db.execute(
        select(DeepMentoringReviewQueue).where(
            DeepMentoringReviewQueue.scheduled_session_id == first["session_id"],
            DeepMentoringReviewQueue.raw_name == "Ally Snarl",
        )
    ).scalar_one()
    resolve_zoom_attendee(
        db, review_row.id, "assign", world["alice_email"], "pytest-resolver",
    )
    db.close()

    db = get_session()
    attendance_after_resolve = db.execute(
        select(DeepMentoringAttendance).where(
            DeepMentoringAttendance.scheduled_session_id == first["session_id"],
            DeepMentoringAttendance.participant_id == world["alice"],
        )
    ).scalar_one()
    db.close()
    assert attendance_after_resolve.minutes == 20

    # Re-upload the SAME file for the same session.
    db = get_session()
    second = import_attendance(
        db, world["group_id"], 6, pd.read_csv(zoom_path), "zoom.csv", IMPORTED_BY,
    )
    db.close()

    assert second["review_created"] == 0  # not re-asked
    assert second["session_id"] == first["session_id"]

    db = get_session()
    alice_rows = db.execute(
        select(DeepMentoringAttendance).where(
            DeepMentoringAttendance.scheduled_session_id == first["session_id"],
            DeepMentoringAttendance.participant_id == world["alice"],
        )
    ).scalars().all()
    review_rows = db.execute(
        select(DeepMentoringReviewQueue).where(
            DeepMentoringReviewQueue.scheduled_session_id == first["session_id"],
            DeepMentoringReviewQueue.raw_name == "Ally Snarl",
        )
    ).scalars().all()
    db.close()

    assert len(alice_rows) == 1  # updated in place, never duplicated
    assert alice_rows[0].minutes == 20
    assert len(review_rows) == 1  # the one resolved row, never a second


def test_unmatched_attendee_creates_a_zoom_attendee_review_row(world):

    import pandas as pd

    zoom_path = world["tmp_path"] / "zoom.csv"
    _write_zoom_csv(zoom_path, [
        ("Total Stranger", "stranger@example-test.com", 15, "Yes"),
    ])

    db = get_session()
    result = import_attendance(
        db, world["group_id"], 3, pd.read_csv(zoom_path), "zoom.csv",
        IMPORTED_BY,
    )
    db.close()

    assert result["present"] == 0
    assert result["review_created"] == 1

    db = get_session()
    review_row = db.execute(
        select(DeepMentoringReviewQueue).where(
            DeepMentoringReviewQueue.scheduled_session_id == result["session_id"]
        )
    ).scalar_one()
    db.close()

    assert review_row.kind == "zoom_attendee"
    assert review_row.raw_name == "Total Stranger"
    assert review_row.minutes == 15
    assert review_row.resolved_at is None


def test_host_and_nasscom_domain_rows_are_skipped_entirely(world):

    import pandas as pd

    zoom_path = world["tmp_path"] / "zoom.csv"
    _write_zoom_csv(zoom_path, [
        ("Host Account", "host@nasscomfoundation.org", 90, "No"),
        ("Also Nasscom", "someone@nasscomfoundation.org", 5, "Yes"),
    ])

    db = get_session()
    result = import_attendance(
        db, world["group_id"], 4, pd.read_csv(zoom_path), "zoom.csv",
        IMPORTED_BY,
    )
    db.close()

    assert result["present"] == 0
    assert result["review_created"] == 0


def test_unknown_group_id_raises_group_not_found(world):

    import pandas as pd

    zoom_path = world["tmp_path"] / "zoom.csv"
    _write_zoom_csv(zoom_path, [(world["alice_name"], world["alice_email"], 1, "Yes")])

    db = get_session()
    try:
        with pytest.raises(GroupNotFoundError):
            import_attendance(
                db, 999999999, 1, pd.read_csv(zoom_path), "zoom.csv",
                IMPORTED_BY,
            )
    finally:
        db.close()


def test_blank_imported_by_is_refused(world):

    import pandas as pd

    zoom_path = world["tmp_path"] / "zoom.csv"
    _write_zoom_csv(zoom_path, [(world["alice_name"], world["alice_email"], 1, "Yes")])

    db = get_session()
    try:
        with pytest.raises(ValueError):
            import_attendance(
                db, world["group_id"], 1, pd.read_csv(zoom_path), "zoom.csv",
                "   ",
            )
    finally:
        db.close()


# =========================================================
# the HTTP endpoint - role-gating and wiring
# =========================================================

ACCOUNT_EMAIL_PREFIX = "pytest.dmattendance.acct."
PASSWORD = "PytestDmAttendanceOnly123!"


def _cleanup_accounts():
    session = get_session()
    session.query(User).filter(
        User.email.like(f"{ACCOUNT_EMAIL_PREFIX}%")
    ).delete(synchronize_session=False)
    session.commit()
    session.close()


@pytest.fixture
def tokens():

    _cleanup_accounts()
    previous_switch = os.environ.get(ENABLED_ENV)

    accounts = {
        "admin": f"{ACCOUNT_EMAIL_PREFIX}admin@nasscomfoundation.org",
        "send_engine": f"{ACCOUNT_EMAIL_PREFIX}sendengine@nasscomfoundation.org",
    }
    tokens = {}

    try:
        for role, email in accounts.items():
            session = get_session()
            _, error = user_admin.create_user(session, email, PASSWORD, role=role)
            session.close()
            assert error is None, error

            response = client.post(
                "/auth/login", json={"email": email, "password": PASSWORD}
            )
            assert response.status_code == 200, response.text
            tokens[role] = response.json()["access_token"]

        yield tokens

    finally:
        _cleanup_accounts()
        if previous_switch is None:
            os.environ.pop(ENABLED_ENV, None)
        else:
            os.environ[ENABLED_ENV] = previous_switch


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_upload_is_refused_without_admin_role(world, tokens):

    zoom_path = world["tmp_path"] / "zoom.csv"
    _write_zoom_csv(zoom_path, [(world["alice_name"], world["alice_email"], 1, "Yes")])

    with open(zoom_path, "rb") as handle:
        response = client.post(
            f"/deep-mentoring/groups/{world['group_id']}/sessions/1/attendance",
            files={"file": ("zoom.csv", handle, "text/csv")},
            headers=_auth(tokens["send_engine"]),
        )

    assert response.status_code == 403


def test_upload_unknown_group_is_404(world, tokens):

    zoom_path = world["tmp_path"] / "zoom.csv"
    _write_zoom_csv(zoom_path, [(world["alice_name"], world["alice_email"], 1, "Yes")])

    with open(zoom_path, "rb") as handle:
        response = client.post(
            "/deep-mentoring/groups/999999999/sessions/1/attendance",
            files={"file": ("zoom.csv", handle, "text/csv")},
            headers=_auth(tokens["admin"]),
        )

    assert response.status_code == 404


def test_upload_end_to_end_creates_attendance(world, tokens):

    zoom_path = world["tmp_path"] / "zoom.csv"
    _write_zoom_csv(zoom_path, [
        (world["alice_name"], world["alice_email"], 30, "Yes"),
    ])

    with open(zoom_path, "rb") as handle:
        response = client.post(
            f"/deep-mentoring/groups/{world['group_id']}/sessions/5/attendance",
            files={"file": ("zoom.csv", handle, "text/csv")},
            headers=_auth(tokens["admin"]),
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["present"] == 1
    assert body["attendance_created"] == 1

    db = get_session()
    row = db.execute(
        select(DeepMentoringAttendance).where(
            DeepMentoringAttendance.scheduled_session_id == body["session_id"],
            DeepMentoringAttendance.participant_id == world["alice"],
        )
    ).scalar_one()
    db.close()

    assert row.minutes == 30
