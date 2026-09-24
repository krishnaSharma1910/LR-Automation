"""
=========================================================
Learning Report Automation

Module:
    test_deep_mentoring_db_workbook_export.py

Purpose:
    lr/deep_mentoring/db_workbook_export.py - the database-backed
    workbook export - against a real database with throwaway rows
    removed afterwards. Builds a small synthetic world (linked and
    unlinked roster rows, a session with attendance, an open
    zoom_attendee review row, a warning) and checks the resulting
    workbook's sheets, since this module is a thin adapter into
    workbook.py's already-tested build_workbook().

Usage:
    pytest tests/test_deep_mentoring_db_workbook_export.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import openpyxl
import pytest
from sqlalchemy import select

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
)
from lr.db.session import get_session
from lr.deep_mentoring.db_workbook_export import export_workbook

EMAIL_PREFIX = "pytest.dmexport."
COMPANY_NAME = "Pytest Deep Mentoring Export Company"
GROUP_REF = "PYTEST-DM-EXPORT-AI-01"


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

    company = Company(name=COMPANY_NAME, worksheet_name="Pytest DM Export")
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
        name="Pytest DM Export Group", type=100000001,
        external_system="deep_mentoring", external_ref=GROUP_REF,
    )
    session.add(group)
    session.flush()

    session.add(GroupMember(group_id=group.id, participant_id=alice.id, added_by="pytest"))
    session.flush()
    session.add(DeepMentoringRosterLink(
        group_id=group.id, participant_id=alice.id,
        roster_email=alice.email, roster_name=alice.name,
        link_method="exact_email", link_score=100.0, imported_by="pytest",
    ))

    # Bob is deliberately NOT linked - an open roster_link review
    # row is the only trace of him.
    session.add(DeepMentoringReviewQueue(
        group_id=group.id, scheduled_session_id=None, kind="roster_link",
        raw_name=bob.name, raw_email=bob.email,
        reason="No exact name match.", candidates=[],
    ))

    scheduled_session = ScheduledSession(group_id=group.id, sequence_number=1)
    session.add(scheduled_session)
    session.flush()

    session.add(DeepMentoringAttendance(
        scheduled_session_id=scheduled_session.id, participant_id=alice.id,
        roster_email=alice.email, roster_name=alice.name,
        link_method="exact_email", link_score=100.0,
        source="zoom.csv", minutes=42,
    ))
    session.add(DeepMentoringReviewQueue(
        group_id=group.id, scheduled_session_id=scheduled_session.id,
        kind="zoom_attendee", raw_name="Total Stranger", raw_email=None,
        reason="No confident match.", candidates=[], minutes=10,
    ))
    session.add(DeepMentoringWarning(
        group_id=group.id, scheduled_session_id=scheduled_session.id,
        type="filename_mismatch", detail="File doesn't obviously name the technology.",
    ))

    session.commit()

    ids = {
        "alice_email": alice.email, "alice_name": alice.name,
        "bob_email": bob.email, "bob_name": bob.name,
        "output_path": tmp_path / "export.xlsx",
    }
    session.close()

    try:
        yield ids
    finally:
        _cleanup()


def test_export_produces_all_five_sheets(world):

    db = get_session()
    summary = export_workbook(db, world["output_path"])
    db.close()

    assert world["output_path"].exists()

    workbook = openpyxl.load_workbook(world["output_path"])
    assert workbook.sheetnames[:2] == ["Roster Links", "Main"]
    assert "Review" in workbook.sheetnames
    assert "Warnings" in workbook.sheetnames

    assert summary["roster_rows"] == 2
    assert summary["sessions"] == 1
    assert summary["review_rows"] == 2
    assert summary["warning_rows"] == 1


def test_linked_member_shows_present_on_main_and_company_sheets(world):

    db = get_session()
    export_workbook(db, world["output_path"])
    db.close()

    workbook = openpyxl.load_workbook(world["output_path"])
    main = workbook["Main"]

    header = [cell.value for cell in main[1]]
    name_col = header.index("Name") + 1
    session_1_col = header.index("Session 1") + 1

    alice_row = next(
        row for row in main.iter_rows(min_row=2)
        if row[name_col - 1].value == world["alice_name"]
    )
    assert alice_row[session_1_col - 1].value == "Present"

    company_sheet_name = "Pytest DM Export"
    assert company_sheet_name in workbook.sheetnames
    company_sheet = workbook[company_sheet_name]
    company_header = [cell.value for cell in company_sheet[1]]
    company_rows = [
        row[company_header.index("Name")].value
        for row in company_sheet.iter_rows(min_row=2)
    ]
    assert world["alice_name"] in company_rows
    assert world["bob_name"] not in company_rows  # unlinked -> never on a company sheet


def test_unlinked_member_appears_on_roster_links_only(world):

    db = get_session()
    export_workbook(db, world["output_path"])
    db.close()

    workbook = openpyxl.load_workbook(world["output_path"])
    roster_links = workbook["Roster Links"]

    header = [cell.value for cell in roster_links[1]]
    name_col = header.index("Name")
    method_col = header.index("Link Method")

    bob_row = next(
        row for row in roster_links.iter_rows(min_row=2)
        if row[name_col].value == world["bob_name"]
    )
    assert bob_row[method_col].value == "unlinked"
