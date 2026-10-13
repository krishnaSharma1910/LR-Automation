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
from lr.deep_mentoring.roster_linker import link_roster, link_roster_row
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

def _enriched_row(name, email, group, linked=True, company="Acme"):
    """Mirrors cli.py's enrich_roster_row() output shape - the
    only shape workbook.py ever reads."""

    return {
        "technology": "AI", "name": name, "email": email, "group": group,
        "organization": "", "reference_session_1": None,
        "reference_session_1_filled": False,
        "linked_email": email if linked else None,
        "linked_name": name if linked else None,
        "linked_company_name": company if linked else None,
        "linked_worksheet_name": company if linked else None,
        "link_method": "exact_email" if linked else "unlinked",
        "link_score": 100.0 if linked else None,
    }


def test_build_workbook_blank_vs_absent_and_unmatched_exclusion(tmp_path):

    roster_rows = [
        _enriched_row("Present Person", "present@example.com", "DM-AI-01 (B1)"),
        _enriched_row("Absent Person", "absent@example.com", "DM-AI-01 (B1)"),
        _enriched_row("Other Group Person", "othergroup@example.com", "DM-AI-02 (B1)"),
        _enriched_row("Unmatched Person", "unmatched@example.com", "DM-AI-01 (B1)", linked=False),
    ]

    attendance = {("DM-AI-01 (B1)", 1): {"present@example.com": 30}}
    processed_sessions_by_group = {"DM-AI-01 (B1)": {1}}

    output_path = tmp_path / "out.xlsx"

    build_workbook(
        roster_rows, [1, 2], attendance,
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

    # Attendance reads as words only - no 0/1 count column anywhere.
    for sheet in ("Main", "Acme"):
        headers = [c.value for c in workbook[sheet][1]]
        assert headers == ["Name", "Email", "Company", "Technology", "Group", "Session 1", "Session 2", "Note"]
    assert {
        value for row in workbook["Acme"].iter_rows(min_row=2, min_col=6, max_col=7, values_only=True)
        for value in row
    } <= {"Present", "Absent", None}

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


# =========================================================
# roster_linker
# =========================================================

def _roster_row(name, email, group="DM-AI-01 (B1)", organization=""):

    return {
        "technology": "AI", "name": name, "email": email, "group": group,
        "organization": organization, "reference_session_1": None,
        "reference_session_1_filled": False,
    }


def _participant(id_, name, email, company="Acme"):

    return {
        "id": id_, "name": name, "email": email,
        "company_name": company, "worksheet_name": company,
    }


def test_link_exact_email_match():

    roster_row = _roster_row("Aarti Sangapurkar", "aarti.sangapurkar@siemens.com")
    participants = [_participant(1, "Aarti Abhijeet Sangapurkar", "aarti.sangapurkar@siemens.com")]

    link = link_roster_row(roster_row, participants)

    assert link.method == "exact_email"
    assert link.participant["id"] == 1
    assert not link.review


def test_exact_email_with_clashing_name_goes_to_review():
    """An exact email match must not be trusted blindly - someone
    typing a colleague's address by mistake shouldn't silently
    link to that colleague."""

    roster_row = _roster_row("Totally Different Person", "shared@example.com")
    participants = [_participant(1, "Original Owner", "shared@example.com")]

    link = link_roster_row(roster_row, participants)

    assert link.method == "unlinked"
    assert link.review is True
    assert link.participant is None
    assert "shared@example.com" in link.review_reason or "unrelated" in link.review_reason


def test_ambiguous_exact_name_match_is_never_auto_linked():
    """Two active participants with the exact same name - the
    roster row must go to review, not silently link to either."""

    roster_row = _roster_row("Common Name", "unknownaddress@example.com")
    participants = [
        _participant(1, "Common Name", "common1@example.com"),
        _participant(2, "Common Name", "common2@example.com"),
    ]

    link = link_roster_row(roster_row, participants)

    assert link.method == "unlinked"
    assert link.review is True
    assert len(link.candidates) == 2


def test_name_plus_username_corroboration_links():
    """The real Anu Bhardwaj/Preethi Pulla case: no exact email
    match, but the username is close enough to corroborate the
    one exact name match."""

    roster_row = _roster_row("Anu Bhardwaj", "anu.bhardwaj@in.bosch.com")
    participants = [_participant(1, "Anu Bhardwaj", "anu.bhardwaj@bosch.com")]

    link = link_roster_row(roster_row, participants)

    assert link.method == "name_plus_username"
    assert link.participant["id"] == 1


def test_name_plus_company_corroboration_links():
    """The real Vanaja Karankot case: the username doesn't
    corroborate (a completely different personal-looking address),
    but the roster's free-text organization does."""

    roster_row = _roster_row(
        "Vanaja Karankot", "vkarankot@riministreet.com",
        organization="Rimini Street",
    )
    participants = [
        _participant(1, "Vanaja Karankot", "vkvanaja01@gmail.com", company="Rimini Street"),
    ]

    link = link_roster_row(roster_row, participants)

    assert link.method == "name_plus_company"
    assert link.participant["id"] == 1


def test_company_corroboration_is_a_loose_substring_not_an_alias_table():
    """"BGSW" (a Bosch subsidiary code) must not match "Bosch" -
    the corroboration is a plain substring check, not a lookup
    table of known aliases (see roster_linker.py's docstring)."""

    roster_row = _roster_row(
        "Someone Else", "someone.else@in.bosch.com", organization="BGSW",
    )
    participants = [_participant(1, "Someone Else", "someone.else@bosch.com", company="Bosch")]

    link = link_roster_row(roster_row, participants)

    # Username IS close here ("someone.else" both sides), so this
    # still links - but via the username rule, proving the company
    # rule alone would not have fired for "BGSW" vs "Bosch".
    assert link.method == "name_plus_username"


def test_roster_overrides_beats_automatic_linking():

    roster_row = _roster_row("Some Person", "wrong.email@example.com")
    participants = [
        _participant(1, "Some Person", "wrong.email@example.com"),
        _participant(2, "Real Match", "real.match@example.com"),
    ]

    links = link_roster(
        [roster_row], participants,
        {"wrong.email@example.com": "real.match@example.com"},
    )

    assert links[0].method == "manual_override"
    assert links[0].participant["id"] == 2


def test_link_roster_returns_one_link_per_row():

    roster_rows = [
        _roster_row("Person A", "a@example.com"),
        _roster_row("Person B", "b@example.com"),
    ]
    participants = [_participant(1, "Person A", "a@example.com")]

    links = link_roster(roster_rows, participants, {})

    assert len(links) == 2
    assert links[0].method == "exact_email"
    assert links[1].method == "unlinked"


# =========================================================
# matcher - identity-widened matching (roster email != the
# email a linked member actually attends Zoom with)
# =========================================================

def test_attendee_matches_on_the_linked_participant_email_when_roster_email_differs():
    """The bug this whole change fixes: the roster lists someone
    under a wrong/different email, but they join Zoom with their
    REAL registered (participant) email. Without identity-widened
    matching this would show as an unknown attendee AND mark the
    roster member absent - wrong in both directions."""

    member = _members(("Anu Bhardwaj", "anu.bhardwaj@in.bosch.com"))[0]
    member["linked_email"] = "anu.bhardwaj@bosch.com"
    member["linked_name"] = "Anu Bhardwaj"

    group_members = [member]

    # Attends Zoom with the PARTICIPANT email, not the roster email.
    zoom_df = _zoom_df(("Anu Bhardwaj", "anu.bhardwaj@bosch.com", 45, "Yes"))

    outcome = match_zoom_file(
        zoom_df, "DM-AI-01 (B1)", 1, group_members, group_members, {}, "test.csv"
    )

    # Keyed by the member's own roster email - the stable
    # identifier used throughout the workbook - even though the
    # match itself came in on the linked participant email.
    assert outcome.present_minutes == {"anu.bhardwaj@in.bosch.com": 45}
    assert outcome.review_rows == []


# =========================================================
# roster_overrides.csv - the "email maps to itself" path
# (the real Neha Seledar / Sajitha MS case: an exact-email
# match whose name looked unrelated, confirmed by Krishna)
# =========================================================

def test_override_where_roster_email_equals_participant_email():
    """The exact real-world case: the roster email and the
    participant's registered email are IDENTICAL (that's WHY the
    row had an exact_email candidate at all) - only the name
    looked unrelated. Confirming via roster_overrides.csv maps
    that email to itself. Must still resolve to manual_override,
    not silently no-op."""

    roster_row = _roster_row("Neha Seledar", "neha.kapoor@evernorth.com")
    participants = [_participant(1, "Neha Kapoor", "neha.kapoor@evernorth.com")]

    # Without an override: exact email match, but the name score
    # is well under the 50 floor - flagged for review, not linked.
    unresolved = link_roster_row(roster_row, participants)
    assert unresolved.method == "unlinked"
    assert unresolved.review is True

    links = link_roster(
        [roster_row], participants,
        {"neha.kapoor@evernorth.com": "neha.kapoor@evernorth.com"},
    )

    assert links[0].method == "manual_override"
    assert links[0].participant["id"] == 1


def test_override_resolving_a_review_row_keeps_the_mismatch_visible():
    """Confirming a flagged row via roster_overrides.csv must not
    make the original discrepancy disappear without a trace - the
    Roster Links sheet's Note column should still say why this one
    needed a human, even though it's now linked."""

    roster_row = _roster_row("Sajitha MS", "sajitha.mannarathusankaran@cognizant.com")
    participants = [_participant(
        1, "Sajitha Mannarathu Sankaran",
        "sajitha.mannarathusankaran@cognizant.com",
    )]

    links = link_roster(
        [roster_row], participants,
        {
            "sajitha.mannarathusankaran@cognizant.com":
                "sajitha.mannarathusankaran@cognizant.com",
        },
    )

    link = links[0]

    assert link.method == "manual_override"
    assert link.note is not None
    assert "names look unrelated" in link.note


def test_routine_override_with_no_prior_flag_has_no_note():
    """An override on a row that had already linked cleanly (no
    review at all - Krishna just wants to redirect it to someone
    else) shouldn't manufacture a Note out of nothing."""

    roster_row = _roster_row("Real Person", "real.person@example.com")
    participants = [
        _participant(1, "Real Person", "real.person@example.com"),
        _participant(2, "Intended Target", "intended@example.com"),
    ]

    # Confirm it would have linked cleanly (exact_email, no review)
    # without the override, so the override below is genuinely
    # routine, not resolving a flagged row.
    clean_link = link_roster_row(roster_row, participants)
    assert clean_link.method == "exact_email"
    assert clean_link.review is False

    links = link_roster(
        [roster_row], participants,
        {"real.person@example.com": "intended@example.com"},
    )

    assert links[0].method == "manual_override"
    assert links[0].participant["id"] == 2
    assert links[0].note is None
