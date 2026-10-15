"""
=========================================================
Learning Report Automation

Module:
    test_zoom_parser_and_bosch_ids.py

Purpose:
    Two fixes from the 2026-10 attendance review:
    - a section after the attendee table no longer turns into fake
      attendees ("is guest", "yes" in the August 2026 queue);
    - a Bosch ID-style address (iff3kor@bosch.com) goes to the
      review queue instead of being ignored outright.

Usage:
    pytest tests/test_zoom_parser_and_bosch_ids.py -v

Author:
    Krishna Sharma
=========================================================
"""

import pandas as pd

from config.schema import ZOOM_COLUMNS
from lr.db import write_path
from lr.db.models import UnmatchedAttendee
from lr.db.sandbox_seed import seed_sandbox
from lr.db.sandbox_session import get_sandbox_session
from lr.parsers.zoom_parser import ZoomParser
from lr.reports.company_report import CompanyReport
from lr.rules.attendance_rules import classify_unmatched, classify_unmatched_attendees

ZOOM_FILE = """Attendee Report
Topic,Webinar ID,Actual Start Time,Actual Duration (minutes)
Nasscom Foundation | WWRT Cohort 6-Phase 2 | Cloud Computing -Session 1-August 2026,111,"18/08/2026 11:00:00 AM",112
Attendee Details
Attended,User Name (Original Name),First Name,Last Name,Email,Registration Time,Approval Status,Join Time,Leave Time,Time in Session (minutes),Is Guest,Country/Region Name
Yes,Nisha N,Nisha,N,iff3kor@bosch.com,"02/08/2026 02:59:54 PM",approved,"18/08/2026 11:00:12 AM","18/08/2026 12:30:01 PM",90,Yes,India
Yes,Asha Menon,Asha,Menon,asha.menon@aon-seed.example,"02/08/2026 02:59:54 PM",approved,"18/08/2026 11:01:00 AM","18/08/2026 12:00:00 PM",59,Yes,India

User Name,Join Time,Leave Time,Time in Session (minutes),Is Guest,Country/Region Name
Join Time,is guest
"18/08/2026 11:06:06 AM",yes
"""


def test_rows_after_the_attendee_table_are_not_attendees(tmp_path):
    path = tmp_path / "zoom.csv"
    path.write_text(ZOOM_FILE, encoding="utf-8")

    df = ZoomParser.load(path)

    assert sorted(df[ZOOM_COLUMNS["email"]]) == ["asha.menon@aon-seed.example", "iff3kor@bosch.com"]


def test_a_bosch_id_email_needs_review_not_ignored():
    assert classify_unmatched("iff3kor@bosch.com") == ("Needs Review", "Bosch ID email")
    assert classify_unmatched("hbw1cob@bosch.com") == ("Needs Review", "Bosch ID email")


def test_a_bosch_id_reaches_the_review_list():
    ignored, review = classify_unmatched_attendees(pd.DataFrame({"email": ["iff3kor@bosch.com"]}))

    assert ignored.empty
    assert list(review["email"]) == ["iff3kor@bosch.com"]


# Zoom lists registrants who never joined with 0 minutes. Once Bosch
# IDs stopped being ignored, those rows turned 26 cells from 0 into
# "Review" in the 2026-10 recalculation.
def _candidates(minutes):
    return pd.DataFrame({
        "zoom_email": ["eqg2kor@bosch.com"],
        "zoom_name": ["Aishwarya"],
        "attendance_minutes": [minutes],
        "candidate_email": ["asha.menon@aon-seed.example"],
        "confidence": [90.0],
    })


def test_a_registrant_who_never_joined_does_not_flag_review():
    assert CompanyReport.build_review_lookup(_candidates(0)) == set()
    assert CompanyReport.build_review_lookup(_candidates(45)) == {"asha.menon@aon-seed.example"}


def test_a_rejected_suggestion_is_remembered_for_that_cycle_and_subject():
    seed_sandbox()
    session = get_sandbox_session()
    try:
        cycle, _ = write_path.get_or_create_reporting_cycle(
            session, cohort="6", phase="2", month="September", year="2026"
        )
        session.commit()
        lookup = write_path.build_technology_lookup(session)
        write_path.write_unmatched_attendees(
            session, ignored_df=pd.DataFrame(), name_unmatched_df=pd.DataFrame(),
            name_suggestions_df=_candidates(7).assign(zoom_email=["PoojaK@nasscomfoundation.org"]),
            technology_name="LMS", technology_lookup=lookup, reporting_cycle=cycle, batch_run_file=None,
        )
        row = session.query(UnmatchedAttendee).one()
        row.review_status = "rejected"
        session.commit()

        assert write_path.rejected_review_emails(session, cycle, "LMS") == {"poojak@nasscomfoundation.org"}
        assert write_path.rejected_review_emails(session, cycle, "AI") == set()
    finally:
        session.close()


def test_a_registrant_who_never_joined_is_kept_but_not_queued():
    seed_sandbox()
    session = get_sandbox_session()
    try:
        cycle, _ = write_path.get_or_create_reporting_cycle(
            session, cohort="6", phase="2", month="June", year="2026"
        )
        session.commit()

        write_path.write_unmatched_attendees(
            session,
            ignored_df=pd.DataFrame(),
            name_unmatched_df=pd.DataFrame({
                "email": ["ghost@gmail.com"], "attendance_minutes": [0],
            }),
            name_suggestions_df=_candidates(0),
            technology_name="AI",
            technology_lookup=write_path.build_technology_lookup(session),
            reporting_cycle=cycle,
            batch_run_file=None,
        )

        rows = {r.raw_email: r for r in session.query(UnmatchedAttendee)}
        for email in ("ghost@gmail.com", "eqg2kor@bosch.com"):
            assert rows[email].classification == "Ignored"
            assert rows[email].reason == "Registered but did not join"
            assert rows[email].suggested_participant_id is None
    finally:
        session.close()
