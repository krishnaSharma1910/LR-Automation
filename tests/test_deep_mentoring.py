"""
=========================================================
Learning Report Automation

Module:
    test_deep_mentoring.py

Purpose:
    Tests for lr/deep_mentoring - roster normalization helpers,
    the Zoom export parser, the matcher (email/name matching,
    skip rules, dedup, resolutions, group-inference and
    filename warnings), the read-only production connection,
    and the workbook writer. Uses small synthetic fixtures
    built in-memory or under tmp_path - never the real Deep
    Mentoring files under data/deep_mentoring/, which are
    gitignored and contain real participant data.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from pathlib import Path

import openpyxl
import pandas as pd
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from lr.db.session import DATABASE_URL
from lr.deep_mentoring.cli import _reference_diff_warnings, load_resolutions
from lr.deep_mentoring.constants import DM_ZOOM_COLUMNS
from lr.deep_mentoring.matcher import filename_mismatch_warning, match_zoom_file
from lr.deep_mentoring.readonly_db import build_readonly_engine
from lr.deep_mentoring.roster import (
    normalize_email,
    normalize_group_code,
    normalized_token_set,
    strip_trailing_parenthetical,
)
from lr.deep_mentoring.workbook import NOT_MATCHED_NOTE, build_workbook


# =========================================================
# roster helpers
# =========================================================

def test_strip_trailing_parenthetical():

    assert strip_trailing_parenthetical("Shirisha Nampalli (BR)") == "Shirisha Nampalli"
    assert strip_trailing_parenthetical("Malini Mukherjee (Malini)") == "Malini Mukherjee"
    assert strip_trailing_parenthetical("No Parens Here") == "No Parens Here"


def test_normalized_token_set_ignores_order_and_case():

    assert normalized_token_set("Shirisha Nampalli") == normalized_token_set("nampalli SHIRISHA")


def test_normalize_email_treats_none_and_nan_as_empty():

    assert normalize_email(None) == ""
    assert normalize_email(float("nan")) == ""
    assert normalize_email("  Someone@Example.COM ") == "someone@example.com"


def test_normalize_group_code_strips_trailing_space_but_keeps_bracket():

    assert normalize_group_code("DM-RPA-01 (B1B2I2) ") == "DM-RPA-01 (B1B2I2)"


# =========================================================
# DeepMentoringZoomParser
# =========================================================

def test_zoom_export_parser_handles_missing_email_and_casts_minutes(tmp_path):

    from lr.deep_mentoring.zoom_export_parser import DeepMentoringZoomParser

    csv_path = tmp_path / "export.csv"
    csv_path.write_text(
        "Name (original name),Email,Total duration (minutes),Guest\n"
        "Jane Doe,jane@example.com,42,Yes\n"
        "No Email Person,,10,Yes\n"
        "Host,host@nasscomfoundation.org,99,No\n"
    )

    df = DeepMentoringZoomParser.load(csv_path)

    assert list(df.columns) == list(DM_ZOOM_COLUMNS.values())
    assert df.loc[1, DM_ZOOM_COLUMNS["email"]] == ""
    assert df[DM_ZOOM_COLUMNS["minutes"]].tolist() == [42, 10, 99]


def test_zoom_export_parser_raises_on_missing_column(tmp_path):

    from lr.deep_mentoring.zoom_export_parser import DeepMentoringZoomParser

    csv_path = tmp_path / "bad.csv"
    csv_path.write_text("Name (original name),Email\nJane,jane@example.com\n")

    with pytest.raises(ValueError):
        DeepMentoringZoomParser.load(csv_path)


# =========================================================
# matcher - fixtures
# =========================================================

def _members(*rows):
    """rows: (name, email) tuples, all in the same test group."""

    return [
        {"technology": "AI", "name": name, "email": email,
         "group": "DM-AI-01 (B1)", "reference_session_1": None}
        for name, email in rows
    ]


def _zoom_df(*rows):
    """rows: (name, email, minutes, guest) tuples."""

    return pd.DataFrame(
        rows,
        columns=list(DM_ZOOM_COLUMNS.values()),
    )


def test_exact_email_match_wins_over_name_mismatch():

    members = _members(("Aarti Abhijeet Sangapurkar", "aarti.sangapurkar@siemens.com"))
    zoom_df = _zoom_df(("Aarti Sangapurkar", "aarti.sangapurkar@siemens.com", 72, "Yes"))

    outcome = match_zoom_file(
        zoom_df, "DM-AI-01 (B1)", 1, members, members, {}, "test.csv"
    )

    assert outcome.present_minutes == {"aarti.sangapurkar@siemens.com": 72}
    assert outcome.review_rows == []


def test_name_token_match_ignoring_order_and_parenthetical():

    members = _members(("Shirisha Nampalli", "shirisha.nampalli@broadridge.com"))
    zoom_df = _zoom_df(("Shirisha Nampalli (BR)", "", 36, "Yes"))

    outcome = match_zoom_file(
        zoom_df, "DM-AI-01 (B1)", 1, members, members, {}, "test.csv"
    )

    assert outcome.present_minutes == {"shirisha.nampalli@broadridge.com": 36}


def test_dedupe_sums_minutes_for_same_participant_across_rows():

    members = _members(("Harathi Basam", "hbasam@riministreet.com"))
    zoom_df = _zoom_df(
        ("Harathi Basam", "hbasam@riministreet.com", 80, "Yes"),
        ("Harathi Basam", "hbasam@riministreet.com", 1, "Yes"),
    )

    outcome = match_zoom_file(
        zoom_df, "DM-AI-01 (B1)", 1, members, members, {}, "test.csv"
    )

    assert outcome.present_minutes == {"hbasam@riministreet.com": 81}


def test_skips_host_and_nasscomfoundation_domain_entirely():

    members = _members(("Puja Negi", "puja@nasscomfoundation.org"))
    zoom_df = _zoom_df(
        ("WWRT - Nasscom Foundation", "wwrt@nasscomfoundation.org", 140, "No"),
        ("Puja Negi", "puja@nasscomfoundation.org", 41, "Yes"),
    )

    outcome = match_zoom_file(
        zoom_df, "DM-AI-01 (B1)", 1, members, members, {}, "test.csv"
    )

    assert outcome.present_minutes == {}
    assert outcome.review_rows == []


def test_review_candidates_are_never_floored_by_a_confidence_threshold():
    """
    lr.reconciliation.name_reconciliation.NameReconciliation
    drops candidates below MIN_CONFIDENCE=80 - Phase 1
    deliberately doesn't reuse that class, since it wants
    sub-threshold candidates surfaced too (e.g. the real
    KorrapatiA -> Aishwarya Korrapati case scores ~62).
    """

    members = _members(
        ("Aishwarya Korrapati", "aishwarya.korrapati@broadridge.com"),
        ("Nampalli Shirisha", "shirisha.nampalli@broadridge.com"),
    )
    zoom_df = _zoom_df(("KorrapatiA", "", 42, "Yes"))

    outcome = match_zoom_file(
        zoom_df, "DM-AI-01 (B1)", 1, members, members, {}, "test.csv"
    )

    assert outcome.present_minutes == {}
    assert len(outcome.review_rows) == 1

    top_candidate = outcome.review_rows[0]["candidates"][0]

    assert top_candidate["candidate_name"] == "Aishwarya Korrapati"
    assert top_candidate["score"] < 80


def test_resolutions_move_a_review_row_to_present():

    members = _members(("Aastha Shrivastava", "aastha.shrivastava@csgi.com"))
    zoom_df = _zoom_df(("Aastha", "", 24, "Yes"))

    resolutions = {
        ("DM-AI-01 (B1)", 1, "Aastha", ""): "aastha.shrivastava@csgi.com",
    }

    outcome = match_zoom_file(
        zoom_df, "DM-AI-01 (B1)", 1, members, members, resolutions, "test.csv"
    )

    assert outcome.present_minutes == {"aastha.shrivastava@csgi.com": 24}
    assert outcome.review_rows == []


def test_resolution_reject_drops_the_row_without_matching_anyone():

    members = _members(("Aastha Shrivastava", "aastha.shrivastava@csgi.com"))
    zoom_df = _zoom_df(("Random Guest", "", 5, "Yes"))

    resolutions = {
        ("DM-AI-01 (B1)", 1, "Random Guest", ""): "reject",
    }

    outcome = match_zoom_file(
        zoom_df, "DM-AI-01 (B1)", 1, members, members, resolutions, "test.csv"
    )

    assert outcome.present_minutes == {}
    assert outcome.review_rows == []


def test_group_inference_warning_when_attendee_belongs_elsewhere():

    group_members = _members(("Only Member", "only@example.com"))

    full_roster = group_members + [{
        "technology": "AI", "name": "Wrong Group Person",
        "email": "wrong@example.com", "group": "DM-AI-02 (B1)",
        "reference_session_1": None,
    }]

    zoom_df = _zoom_df(("Wrong Group Person", "wrong@example.com", 10, "Yes"))

    outcome = match_zoom_file(
        zoom_df, "DM-AI-01 (B1)", 1, group_members, full_roster, {}, "test.csv"
    )

    assert any(
        warning["type"] == "group_inference_disagreement"
        for warning in outcome.warnings
    )


def test_filename_mismatch_warning_flags_an_unrelated_filename():

    warning = filename_mismatch_warning("DM-CS-03 (I1I2A)", "totally_unrelated_export.csv")

    assert warning is not None
    assert warning["type"] == "filename_mismatch"


def test_filename_mismatch_warning_accepts_a_matching_filename():

    assert filename_mismatch_warning("DM-CS-03 (I1I2A)", "Deep Mentoring- Cyber Security.csv") is None
    assert filename_mismatch_warning("DM-AI-16 (I1)", "Deep Mentoring-AI.csv") is None


# =========================================================
# readonly_db
# =========================================================

def test_readonly_engine_rejects_non_postgres_url():

    with pytest.raises(ValueError):
        build_readonly_engine("sqlite:///:memory:")


@pytest.mark.skipif(
    not DATABASE_URL.startswith("postgresql"),
    reason="default_transaction_read_only is a Postgres session "
           "option; only meaningful against a real Postgres "
           "connection. Targets the locally-configured "
           "DATABASE_URL, never production.",
)
def test_write_attempt_raises_under_readonly_connection():

    engine = build_readonly_engine(DATABASE_URL)

    try:

        with engine.connect() as connection:

            with pytest.raises(DBAPIError):

                connection.execute(text(
                    "INSERT INTO participants "
                    "(name, email, is_spoc, is_active, company_id) "
                    "VALUES ('__dm_readonly_test__', "
                    "'__dm_readonly_test__@example.invalid', "
                    "false, true, NULL)"
                ))

    finally:
        engine.dispose()


# =========================================================
# workbook
# =========================================================

def test_build_workbook_blank_vs_absent_and_unmatched_exclusion(tmp_path):

    roster_rows = [
        {"technology": "AI", "name": "Present Person",
         "email": "present@example.com", "group": "DM-AI-01 (B1)",
         "reference_session_1": None},
        {"technology": "AI", "name": "Absent Person",
         "email": "absent@example.com", "group": "DM-AI-01 (B1)",
         "reference_session_1": None},
        {"technology": "AI", "name": "Other Group Person",
         "email": "othergroup@example.com", "group": "DM-AI-02 (B1)",
         "reference_session_1": None},
        {"technology": "AI", "name": "Unmatched Person",
         "email": "unmatched@example.com", "group": "DM-AI-01 (B1)",
         "reference_session_1": None},
    ]

    participant_lookup = {
        "present@example.com": {
            "name": "Present Person", "email": "present@example.com",
            "company_name": "Acme", "worksheet_name": "Acme", "is_active": True,
        },
        "absent@example.com": {
            "name": "Absent Person", "email": "absent@example.com",
            "company_name": "Acme", "worksheet_name": "Acme", "is_active": True,
        },
        "othergroup@example.com": {
            "name": "Other Group Person", "email": "othergroup@example.com",
            "company_name": "Acme", "worksheet_name": "Acme", "is_active": True,
        },
    }

    attendance = {("DM-AI-01 (B1)", 1): {"present@example.com": 30}}
    processed_sessions_by_group = {"DM-AI-01 (B1)": {1}}

    output_path = tmp_path / "out.xlsx"

    build_workbook(
        roster_rows, participant_lookup, {}, [1, 2], attendance,
        processed_sessions_by_group, [], [], output_path,
    )

    workbook = openpyxl.load_workbook(output_path)

    main_rows = {
        row[0]: row for row in workbook["Main"].iter_rows(min_row=2, values_only=True)
    }

    # Session 1 was processed for DM-AI-01 - Present/Absent, not blank.
    assert main_rows["Present Person"][5] == "Present"
    assert main_rows["Absent Person"][5] == "Absent"

    # Session 2 was never processed for any group - blank.
    assert main_rows["Present Person"][6] is None
    assert main_rows["Absent Person"][6] is None

    # DM-AI-02 never had session 1 processed either - blank there
    # even though session 1 exists as a column globally.
    assert main_rows["Other Group Person"][5] is None

    # Unmatched participant: no company, flagged, still on Main.
    # (openpyxl reads a cell written with "" back as None, not "".)
    assert main_rows["Unmatched Person"][2] is None
    assert main_rows["Unmatched Person"][-1] == NOT_MATCHED_NOTE

    # Excluded from every company sheet.
    assert "Acme" in workbook.sheetnames
    acme_names = [
        row[0] for row in workbook["Acme"].iter_rows(min_row=2, values_only=True)
    ]
    assert "Unmatched Person" not in acme_names
    assert set(acme_names) == {"Present Person", "Absent Person", "Other Group Person"}


# =========================================================
# _reference_diff_warnings
# =========================================================

def _reference_roster_row(name, email, reference_session_1, filled):

    return {
        "technology": "AI", "name": name, "email": email,
        "group": "DM-AI-15 (B2)", "reference_session_1": reference_session_1,
        "reference_session_1_filled": filled,
    }


def test_reference_diff_warnings_skips_entirely_blank_group():
    """A group whose whole "DM Session 1" column is blank (no
    hand-tally was ever done for its real session 1) must not be
    compared cell-by-cell - that would manufacture a "difference"
    for every present member instead of reporting a real one."""

    roster_rows = [
        _reference_roster_row("Present Person", "present@example.com", False, filled=False),
        _reference_roster_row("Absent Person", "absent@example.com", False, filled=False),
    ]

    attendance = {("DM-AI-15 (B2)", 1): {"present@example.com": 10}}

    warnings = _reference_diff_warnings(roster_rows, attendance, "DM-AI-15 (B2)")

    assert warnings == [{
        "type": "no_reference",
        "group": "DM-AI-15 (B2)",
        "detail": "No hand-tally reference for this group/session.",
    }]


def test_reference_diff_warnings_reports_real_difference_when_group_has_some_reference():
    """Mirrors the real DM-AI-15 case: most members have a 'p' in
    the hand-tally column (so the group-level gate passes), one
    member's cell is genuinely blank (treated as "not present" for
    the comparison, same as before this fix) and this pipeline
    found her present anyway - exactly one difference, not two."""

    roster_rows = [
        _reference_roster_row("Marked Present", "marked@example.com", True, filled=True),
        _reference_roster_row("Blank But Present", "blank.present@example.com", False, filled=False),
        _reference_roster_row("Blank And Absent", "blank.absent@example.com", False, filled=False),
    ]

    attendance = {("DM-AI-15 (B2)", 1): {
        "marked@example.com": 10, "blank.present@example.com": 3,
    }}

    warnings = _reference_diff_warnings(roster_rows, attendance, "DM-AI-15 (B2)")

    assert len(warnings) == 1
    assert warnings[0]["type"] == "reference_difference"
    assert "Blank But Present" in warnings[0]["detail"]


# =========================================================
# load_resolutions
# =========================================================

def test_load_resolutions_requires_resolved_by(tmp_path):

    csv_path = tmp_path / "resolutions.csv"
    csv_path.write_text(
        "group,session,raw_name,raw_email,resolution,resolved_by\n"
        "DM-AI-08 (B2),1,Aastha,,aastha.shrivastava@csgi.com,\n"
    )

    with pytest.raises(ValueError, match="resolved_by"):
        load_resolutions(csv_path)


def test_load_resolutions_reads_a_well_formed_file(tmp_path):

    csv_path = tmp_path / "resolutions.csv"
    csv_path.write_text(
        "group,session,raw_name,raw_email,resolution,resolved_by\n"
        "DM-AI-08 (B2),1,Aastha,,aastha.shrivastava@csgi.com,Krishna\n"
        "DM-AI-08 (B2),1,Nobody,,reject,Krishna\n"
    )

    resolutions = load_resolutions(csv_path)

    assert resolutions[("DM-AI-08 (B2)", 1, "Aastha", "")] == "aastha.shrivastava@csgi.com"
    assert resolutions[("DM-AI-08 (B2)", 1, "Nobody", "")] == "reject"


_ACCEPTANCE_FIXTURE = (
    Path(__file__).resolve().parent.parent
    / "data" / "deep_mentoring" / "test_fixtures" / "resolutions_acceptance.csv"
)


@pytest.mark.skipif(
    not _ACCEPTANCE_FIXTURE.exists(),
    reason="gitignored personal-data fixture (data/deep_mentoring/...) - "
           "only present on a machine that ran the Phase 1 acceptance demo",
)
def test_load_resolutions_reads_the_acceptance_fixture():

    resolutions = load_resolutions(_ACCEPTANCE_FIXTURE)

    assert len(resolutions) == 4
    assert resolutions[("DM-AI-08 (B2)", 1, "Aastha", "")] == "aastha.shrivastava@csgi.com"
