"""
The reporting month comes from the Zoom Topic, but the meeting date
wins when the two disagree - October 2026's Cloud Computing export
was titled "August 2026" and wrote October attendance into August.
"""

import main
from lr.metadata.metadata_parser import MetadataParser


def _zoom_export(tmp_path, topic, start):
    path = tmp_path / "zoom.csv"
    path.write_text(
        "﻿Attendee Report\n"
        "Report generated time,03/11/2026 11:58:48 AM\n"
        "Topic,Webinar ID,Actual Start Time,Actual Duration (minutes)\n"
        f'"{topic}",950 8972 5303,"{start}",94\n',
        encoding="utf-8",
    )
    return path


def test_topic_month_that_matches_the_meeting_date_is_kept(tmp_path):
    metadata = MetadataParser.extract(_zoom_export(
        tmp_path,
        "Nasscom Foundation | WWRT Cohort 6-Phase 2 | AI - Session 5 - October 2026",
        "23/10/2026 02:50:57 PM",
    ))

    assert (metadata.month, metadata.year, metadata.month_note) == ("October", "2026", "")


def test_mistitled_topic_takes_the_month_the_session_ran_in(tmp_path):
    # The real October 2026 Cloud Computing export.
    metadata = MetadataParser.extract(_zoom_export(
        tmp_path,
        "Nasscom Foundation | WWRT Cohort 6-Phase 2 | Cloud Computing - Session 5 - August 2026",
        "22/10/2026 10:27:10 AM",
    ))

    assert (metadata.month, metadata.year) == ("October", "2026")
    assert "August 2026" in metadata.month_note
    assert "October 2026" in metadata.month_note


def test_month_first_date_never_moves_a_correctly_titled_file(tmp_path):
    # 10/09/2026 read day-first is September; month-first it is
    # October 9th - which the Topic agrees with, so nothing changes.
    metadata = MetadataParser.extract(_zoom_export(
        tmp_path,
        "WWRT Cohort 6 Phase 2 | Internet of Things | Session 5 | October 2026",
        "10/09/2026 01:56:35 PM",
    ))

    assert (metadata.month, metadata.month_note) == ("October", "")


def test_unreadable_start_time_falls_back_to_the_topic(tmp_path):
    metadata = MetadataParser.extract(_zoom_export(
        tmp_path, "WWRT Cohort 6 Phase 2 | RPA | Session 4 | October 2026", ""
    ))

    assert (metadata.month, metadata.month_note) == ("October", "")


def test_year_mismatch_is_corrected_too(tmp_path):
    metadata = MetadataParser.extract(_zoom_export(
        tmp_path, "WWRT Cohort 6 Phase 2 | RPA | Session 1 | January 2026", "14/01/2027 10:00:00 AM"
    ))

    assert (metadata.month, metadata.year) == ("January", "2027")


def test_lms_skip_reason_names_the_months_it_had_to_choose_between(tmp_path):
    reason = main._lms_skip_reason({
        tmp_path / "Learning_Report_Cohort6_Phase2_October2026.xlsx",
        tmp_path / "Learning_Report_Cohort6_Phase2_August2026.xlsx",
    })

    assert "Cohort 6 Phase 2 - August 2026; Cohort 6 Phase 2 - October 2026" in reason
