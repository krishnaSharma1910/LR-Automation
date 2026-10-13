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
from lr.parsers.zoom_parser import ZoomParser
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
