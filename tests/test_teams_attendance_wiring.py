"""
Teams attendance into the review queue and the monthly report
(lr/api/services/teams_attendance_service.py), on the SQLite sandbox
with stored Graph responses - nothing here calls Graph.

- A session's attendance goes into its month's report and the review
  queue the way a Zoom file's does, and adding it again replaces the
  session's figures instead of adding to them.
- Foundation staff (same tenant, or the domain when the tenant isn't
  known) and the session's trainers are left out and counted - but a
  registered participant never is.
- Guests with no email are queued by Teams identity; zero-minute and
  staff guests are only counted. Approving one credits that session
  only (no mapping), and the credit survives adding the session again.
- A failure saves nothing.
"""

from datetime import date, datetime, timezone

import pytest
from openpyxl import load_workbook
from sqlalchemy import func, select

import main
from lr.api.services import (
    reconciliation_service,
    session_service,
    teams_attendance_service,
)
from lr.api.services.graph_attendance_service import NoAttendanceDataError
from lr.db import write_path
from lr.db.models import (
    AttendanceRecord,
    BatchRun,
    BatchRunFile,
    GraphAttendanceRaw,
    Participant,
    ReconciliationMapping,
    ReportingCycle,
    ScheduledSession,
    Technology,
    Trainer,
    UnmatchedAttendee,
)
from lr.db.sandbox_session import get_sandbox_session
from lr.reports.company_report import CompanyReport
from lr.rules.attendance_rules import staff_by_domain
from tests.test_lms_report_picker import _sandbox  # noqa: F401

TENANT = "11111111-2222-3333-4444-555555555555"
REPORT = "Learning_Report_Cohort6_Phase2_November2026.xlsx"
ASHA = "asha.menon@aon-seed.example"
ROHIT = "rohit.verma@aon-seed.example"
OUTSIDER = "someone@othercorp.example"
TRAINER = "trainer@experts.example"

# 10:00 on 12 November 2026 in India is 04:30 UTC.
STARTS_AT = datetime(2026, 11, 12, 4, 30, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _wiring(_sandbox, monkeypatch):  # noqa: F811 - after _sandbox sets main.OUTPUT_DIR
    monkeypatch.setattr(reconciliation_service, "OUTPUT_DIR", main.OUTPUT_DIR)
    monkeypatch.setenv("GRAPH_TENANT_ID", TENANT)


def _record(email="", name="", minutes=0, tenant="", identity=""):
    return {
        "emailAddress": email,
        "identity": {"id": identity, "displayName": name, "tenantId": tenant},
        "totalAttendanceInSeconds": minutes * 60,
        "attendanceIntervals": [],
    }


EVERYONE = [
    _record(ASHA, "Asha Menon", 50, identity="asha-id"),
    _record(OUTSIDER, "Zzqx Wobblefrog", 30, identity="outsider-id"),
    # Staff by tenant, on a domain that isn't the Foundation's.
    _record("organiser@partner.example", "Organiser", 20, tenant=TENANT, identity="org-id"),
    # Staff by domain, tenant not reported.
    _record("observer@nasscomfoundation.org", "Observer", 15, identity="obs-id"),
    _record(TRAINER, "The Trainer", 55, identity="trainer-id"),
    _record("", "Guest Phone", 40, identity="guest-1"),
    _record("", "Guest Left", 0, identity="guest-2"),
    _record("", "Staff Guest", 10, tenant=TENANT, identity="guest-3"),
    _record("", "Nobody", 5),
]


def _session(records=EVERYONE, trainers=(TRAINER,), **overrides) -> int:
    db = get_sandbox_session()
    try:
        ai = db.execute(select(Technology).where(Technology.name == "AI")).scalar_one()
        row = ScheduledSession(**{
            "subject": "WWRT | Cohort 6 | Phase 2 | AI | November 2026",
            "starts_at": STARTS_AT,
            "technology_id": ai.id,
            "cohort": "6",
            "phase": "2",
            "graph_online_meeting_id": f"meeting-{datetime.now().timestamp()}",
            **overrides,
        })
        row.trainers = [
            db.execute(select(Trainer).where(Trainer.email == email)).scalar_one_or_none()
            or Trainer(name=email, email=email)
            for email in trainers
        ]
        db.add(row)
        db.flush()
        if records is not None:
            db.add(GraphAttendanceRaw(
                scheduled_session_id=row.id,
                graph_online_meeting_id=row.graph_online_meeting_id or "none",
                graph_report_id="report-1",
                raw_response={"id": "report-1", "attendanceRecords": list(records)},
            ))
        db.commit()
        return row.id
    finally:
        db.close()


def _apply(session_id):
    db = get_sandbox_session()
    try:
        return teams_attendance_service.apply_attendance(db, session_id)
    finally:
        db.close()


def _query(statement):
    db = get_sandbox_session()
    try:
        return db.execute(statement).all()
    finally:
        db.close()


def _minutes(email):
    rows = _query(
        select(AttendanceRecord.raw_minutes, AttendanceRecord.status, AttendanceRecord.session_date)
        .join(Participant, Participant.id == AttendanceRecord.participant_id)
        .where(Participant.email == email)
    )
    assert len(rows) == 1, rows
    return rows[0]


def _queue():
    return sorted(
        _query(select(
            UnmatchedAttendee.raw_email, UnmatchedAttendee.raw_identity_id,
            UnmatchedAttendee.attendance_minutes, UnmatchedAttendee.reason,
            UnmatchedAttendee.review_status,
        # SPOCs are written as "Ignored" rows, as for every Zoom file.
        ).where(UnmatchedAttendee.classification == "Needs Review")),
        key=str,
    )


def _cell(email, header="ai"):
    worksheet = load_workbook(main.OUTPUT_DIR / REPORT)["Aon"]
    column_map = CompanyReport.get_column_mapping(worksheet)
    row = CompanyReport.get_participant_rows(worksheet, column_map)[email]
    return worksheet.cell(row=row, column=column_map[header]).value


def test_attendance_goes_into_the_report_and_the_review_queue():
    session_id = _session()

    summary = _apply(session_id)

    assert summary["session_date"] == date(2026, 11, 12)
    assert summary["report_filename"] == REPORT
    assert summary["matched_participants"] == 1
    assert summary["staff_left_out"] == 3          # tenant, domain, staff guest
    assert summary["trainers_left_out"] == 1
    assert summary["queued_for_review"] == 1       # the outsider
    assert summary["guests_queued"] == 1           # Guest Phone
    assert summary["guests_zero_minutes"] == 1     # Guest Left
    assert summary["guests_without_identity"] == 1
    assert summary["warning"] is None

    assert _minutes(ASHA) == (50, "Present", date(2026, 11, 12))
    assert _queue() == sorted([
        (OUTSIDER, None, 30, "Unknown Corporate Email", "pending"),
        (None, "guest-1", 40, write_path.GUEST_REASON, "pending"),
    ], key=str)

    assert _cell(ASHA) == 50

    [(folder_path, status, detail)] = _query(
        select(BatchRun.folder_path, BatchRunFile.status, BatchRunFile.detail)
        .join(BatchRunFile, BatchRunFile.batch_run_id == BatchRun.id)
    )
    assert folder_path == f"teams-session:{session_id}"
    assert status == "success"
    assert "3 staff and 1 trainer(s) left out" in detail


def test_adding_the_same_session_again_replaces_its_figures():
    session_id = _session()

    _apply(session_id)
    _apply(session_id)

    assert _minutes(ASHA)[0] == 50
    assert len(_queue()) == 2
    assert _query(select(func.count(BatchRun.id)))[0][0] == 2


def test_a_trainer_set_after_the_first_run_leaves_the_queue_on_the_next():
    session_id = _session(trainers=())
    _apply(session_id)
    assert (TRAINER, None, 55, "Unknown Corporate Email", "pending") in _queue()

    db = get_sandbox_session()
    try:
        trainer = Trainer(name="The Trainer", email=TRAINER)
        db.add(trainer)
        db.commit()
        session_service.update_session(db, session_id, {"trainer_ids": [trainer.id]})
    finally:
        db.close()

    summary = _apply(session_id)

    assert summary["trainers_left_out"] == 1
    assert (TRAINER, None, 55, "Session trainer", "rejected") in _queue()


def test_a_registered_participant_is_never_left_out():
    # Asha listed as a trainer and reported in the Foundation's tenant.
    session_id = _session(
        records=[_record(ASHA, "Asha Menon", 45, tenant=TENANT, identity="asha-id")],
        trainers=(ASHA,),
    )

    summary = _apply(session_id)

    assert _minutes(ASHA)[0] == 45
    assert summary["staff_left_out"] == summary["trainers_left_out"] == 0


def test_a_foundation_address_with_a_saved_mapping_is_matched_not_left_out():
    observer = "observer@nasscomfoundation.org"
    db = get_sandbox_session()
    try:
        rohit = db.execute(select(Participant).where(Participant.email == ROHIT)).scalar_one()
        db.add(ReconciliationMapping(source_email=observer, registered_participant_id=rohit.id))
        db.commit()
    finally:
        db.close()

    session_id = _session(records=[_record(observer, "Observer", 15, identity="obs-id")], trainers=())

    summary = _apply(session_id)

    assert summary["staff_left_out"] == 0
    assert _minutes(ROHIT)[:2] == (15, "Present")


def test_closing_pending_staff_rows_skips_participants_mapped_and_decided_rows():
    from lr.db.staff_queue_close import close_staff_rows

    _apply(_session())   # a reporting cycle, plus the outsider's pending row

    db = get_sandbox_session()
    try:
        outsider = db.execute(
            select(UnmatchedAttendee).where(UnmatchedAttendee.raw_email == OUTSIDER)
        ).scalar_one()
        asha = db.execute(select(Participant).where(Participant.email == ASHA)).scalar_one()
        db.add(Participant(
            company_id=asha.company_id, name="Registered Staffer",
            email="registered@nasscomfoundation.org",
        ))
        db.add(ReconciliationMapping(
            source_email="mapped@nasscomfoundation.org", registered_participant_id=asha.id,
        ))
        for email, status in [
            ("close.me@nasscomfoundation.org", "pending"),
            ("CLOSE.ME.TOO@NasscomFoundation.org", "pending"),
            ("decided@nasscomfoundation.org", "approved"),
            ("registered@nasscomfoundation.org", "pending"),
            ("mapped@nasscomfoundation.org", "pending"),
        ]:
            db.add(UnmatchedAttendee(
                reporting_cycle_id=outsider.reporting_cycle_id,
                technology_id=outsider.technology_id,
                session_date=outsider.session_date,
                raw_email=email,
                attendance_minutes=10,
                classification="Needs Review",
                review_status=status,
            ))
        db.commit()

        counts = close_staff_rows(db.connection(), apply=True)
        db.commit()
    finally:
        db.close()

    assert counts == {
        "pending rows on the domain": 4,
        "...skipped: a participant's address": 1,
        "...skipped: a mapped address": 1,
        "...to close": 2,
        "closed": 2,
    }
    statuses = dict(_query(select(UnmatchedAttendee.raw_email, UnmatchedAttendee.review_status)))
    assert statuses["close.me@nasscomfoundation.org"] == "rejected"
    assert statuses["CLOSE.ME.TOO@NasscomFoundation.org"] == "rejected"
    assert statuses["decided@nasscomfoundation.org"] == "approved"
    assert statuses["registered@nasscomfoundation.org"] == "pending"
    assert statuses["mapped@nasscomfoundation.org"] == "pending"
    assert statuses[OUTSIDER] == "pending"
    [(reason, reviewed_by)] = _query(
        select(UnmatchedAttendee.reason, UnmatchedAttendee.reviewed_by)
        .where(UnmatchedAttendee.raw_email == "close.me@nasscomfoundation.org")
    )
    assert (reason, reviewed_by) == ("Foundation staff", "auto: left out")


def test_a_guest_approval_credits_that_session_only_and_survives_adding_it_again():
    session_id = _session()
    _apply(session_id)

    db = get_sandbox_session()
    try:
        guest = db.execute(
            select(UnmatchedAttendee).where(UnmatchedAttendee.raw_identity_id == "guest-1")
        ).scalar_one()
        rohit = db.execute(select(Participant).where(Participant.email == ROHIT)).scalar_one()
        result = reconciliation_service.approve_guest(db, guest.id, rohit.id, "admin@example.test")
    finally:
        db.close()

    assert result["review_status"] == "approved"
    assert result["raw_email"] is None
    assert _minutes(ROHIT)[:2] == (40, "Present")
    assert _cell(ROHIT) == 40
    assert _query(select(func.count(ReconciliationMapping.id)))[0][0] == 0

    summary = _apply(session_id)

    assert summary["guests_credited"] == 1
    assert summary["guests_queued"] == 0
    assert _minutes(ROHIT)[:2] == (40, "Present")
    assert _cell(ROHIT) == 40
    assert (None, "guest-1", 40, write_path.GUEST_REASON, "approved") in _queue()


def test_approving_a_guest_refuses_a_row_that_has_an_email():
    _apply(_session())

    db = get_sandbox_session()
    try:
        row = db.execute(
            select(UnmatchedAttendee).where(UnmatchedAttendee.raw_email == OUTSIDER)
        ).scalar_one()
        with pytest.raises(reconciliation_service.NotAGuestError):
            reconciliation_service.approve_guest(db, row.id, 1, "admin@example.test")
    finally:
        db.close()


def test_a_failure_saves_nothing(monkeypatch):
    session_id = _session()

    def broken(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(write_path, "write_guest_attendees", broken)

    with pytest.raises(RuntimeError, match="disk full"):
        _apply(session_id)

    assert _query(select(func.count(AttendanceRecord.id)))[0][0] == 0
    assert _queue() == []
    assert _query(select(func.count(ReportingCycle.id)))[0][0] == 0
    assert not (main.OUTPUT_DIR / REPORT).exists()
    assert _query(select(BatchRunFile.status))[0][0] == "failed"


def test_a_session_needs_a_report_link_and_fetched_attendance():
    with pytest.raises(teams_attendance_service.SessionNotReadyError, match="technology, cohort"):
        _apply(_session(technology_id=None, cohort=None))

    with pytest.raises(NoAttendanceDataError):
        _apply(_session(records=None))


def test_a_month_from_before_roster_snapshots_is_refused():
    session_id = _session()
    _apply(session_id)

    db = get_sandbox_session()
    try:
        cycle = db.execute(select(ReportingCycle)).scalar_one()
        cycle.snapshot_status = "none"
        db.commit()
    finally:
        db.close()

    with pytest.raises(teams_attendance_service.SessionNotReadyError, match="before\\s+roster snapshots"):
        _apply(session_id)


def test_a_wiped_report_is_rebuilt_with_the_month_s_other_technologies():
    _apply(_session())
    other = _session(
        records=[_record(ASHA, "Asha Menon", 60, identity="asha-id")],
        trainers=(),
        technology_id=_query(
            select(Technology.id).where(Technology.name == "Cloud Computing")
        )[0][0],
        starts_at=datetime(2026, 11, 20, 4, 30, tzinfo=timezone.utc),
    )
    (main.OUTPUT_DIR / REPORT).unlink()

    _apply(other)

    assert _cell(ASHA, "ai") == 50
    assert _cell(ASHA, "cloud computing") == 60


def test_the_subject_pre_fills_the_report_link_and_bad_input_is_refused():
    session_id = _session(technology_id=None, cohort=None, phase=None)

    db = get_sandbox_session()
    try:
        item = session_service.get_session_dict(db, session_id)
        ai_id = db.execute(select(Technology.id).where(Technology.name == "AI")).scalar_one()

        assert item["suggestion"] == {"technology_id": ai_id, "cohort": "6", "phase": "2"}
        assert (item["report_month"], item["report_year"]) == ("November", "2026")

        with pytest.raises(session_service.InvalidSessionChangeError, match="must be a number"):
            session_service.update_session(db, session_id, {"cohort": "Cohort 6"})

        updated = session_service.update_session(
            db, session_id,
            {"technology_id": ai_id, "cohort": "06", "phase": "2", "meeting_format": "lecture"},
        )
        assert (updated["cohort"], updated["meeting_format"], updated["suggestion"]) == ("6", "lecture", None)
    finally:
        db.close()


def test_staff_by_domain():
    assert staff_by_domain(["a@nasscomfoundation.org", "B@NASSCOMFOUNDATION.ORG ", "c@other.org"]) == {
        "a@nasscomfoundation.org": "Foundation staff",
        "b@nasscomfoundation.org": "Foundation staff",
    }
