"""
=========================================================
Learning Report Automation

Module:
    test_deep_mentoring_surname_check.py

Purpose:
    roster_linker.link_roster_row() must not auto-link on an
    exact email match when the names don't agree on a surname.
    A shared first name alone scored well past
    EMAIL_NAME_MISMATCH_FLOOR (50) and auto-linked a roster row to
    a different person who shared the email; such a row now goes
    to the review queue with "email matches, surname differs".
    Spelling variants, initials and reversed name order still
    auto-link, and single-word names follow the rule documented
    on surname_corroborates().

    Every name and email here is invented.

Usage:
    pytest tests/test_deep_mentoring_surname_check.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import pytest

from lr.deep_mentoring import roster_linker
from lr.deep_mentoring.roster_linker import link_roster, link_roster_row
from lr.reconciliation.name_reconciliation import name_similarity

SHARED_EMAIL = "anvikara.p@example-test.com"
PARTICIPANT_NAME = "Anvikara Pellowarth"


def _roster_row(name, email=SHARED_EMAIL):
    return {
        "technology": "AI", "name": name, "email": email, "group": "DM-AI-01 (B1)",
        "organization": "", "reference_session_1": None,
        "reference_session_1_filled": False,
    }


def _participants(name=PARTICIPANT_NAME, email=SHARED_EMAIL):
    return [{
        "id": 1, "name": name, "email": email,
        "company_name": "Acme", "worksheet_name": "Acme",
    }]


def _link(roster_name, participant_name=PARTICIPANT_NAME):
    return link_roster_row(_roster_row(roster_name), _participants(participant_name))


def _assert_linked(link):
    assert link.method == "exact_email", link.review_reason
    assert link.participant["id"] == 1
    assert link.review is False


def _assert_surname_review(link):
    assert link.method == "unlinked"
    assert link.participant is None
    assert link.review is True
    assert "email matches, surname differs" in link.review_reason.lower()
    assert getattr(link, "review_code", None) == "email_surname_mismatch"
    assert [c["candidate_email"] for c in link.candidates] == [SHARED_EMAIL]


# ---------------------------------------------------------
# The reported case: shared first name, different surname
# ---------------------------------------------------------

def test_shared_first_name_with_a_different_surname_goes_to_review():
    """Same shape as the reported pair: one shared first name,
    unrelated surnames, and a name score comfortably over the old
    floor - which is why it used to auto-link."""

    assert name_similarity("Anvikara Zelthorne", PARTICIPANT_NAME) > roster_linker.EMAIL_NAME_MISMATCH_FLOOR

    link = _link("Anvikara Zelthorne")

    _assert_surname_review(link)
    assert "Anvikara Zelthorne" in link.review_reason
    assert PARTICIPANT_NAME in link.review_reason


def test_the_review_reason_is_distinct_from_the_unrelated_names_one():
    """A name score under the floor keeps its existing reason and
    no surname code - only the new case is labelled as such."""

    link = link_roster_row(
        _roster_row("Totally Different Person"), _participants("Original Owner"),
    )

    assert link.review is True
    assert "look unrelated" in link.review_reason
    assert getattr(link, "review_code", None) is None


def test_a_shared_middle_name_counts_as_corroboration():
    """The rule is "any non-first word", as asked - a middle name
    agreeing is accepted, like a surname."""

    _assert_linked(_link("Anvikara Moonsel Zelthorne", "Anvikara Moonsel Pellowarth"))


# ---------------------------------------------------------
# Still auto-links
# ---------------------------------------------------------

@pytest.mark.parametrize("roster_name", [
    "Anvikara Pellowarth",       # identical
    "anvikara  PELLOWARTH",      # case and spacing
    "Anvikara Pellowarthe",      # spelling variant of the surname
    "Anvikara Pelowarth",        # spelling variant of the surname
    "Anvikra Pellowarth",        # spelling variant of the first name
    "Pellowarth Anvikara",       # reversed order
    "Anvikara P",                # surname as an initial
    "Anvikara P.",               # ...with a full stop
    "A Pellowarth",              # first name as an initial
    "A. Pellowarth",
    "Anvikara Q Pellowarth",     # extra middle initial
    "Anvikara Pellowarth-Voss",  # double-barrelled on one side
])
def test_corroborating_names_still_auto_link(roster_name):

    _assert_linked(_link(roster_name))


def test_reversed_order_on_the_participant_side_still_auto_links():

    _assert_linked(_link("Anvikara Pellowarth", "Pellowarth Anvikara"))


def test_an_apostrophe_is_not_a_word_break():

    _assert_linked(link_roster_row(
        _roster_row("Tovin D'Arquell"), _participants("Tovin Darquell"),
    ))


# ---------------------------------------------------------
# Initials only - not enough
# ---------------------------------------------------------

def test_two_bare_initials_are_not_corroboration():
    """"A P" agrees with "Anvikara Pellowarth" only on initials -
    at least one whole word has to match."""

    assert roster_linker.surname_corroborates("A P", PARTICIPANT_NAME) is False

    link = _link("A P")

    assert link.method == "unlinked"
    assert link.review is True


def test_a_matching_first_name_with_a_different_surname_initial_goes_to_review():

    _assert_surname_review(_link("Anvikara Z"))


# ---------------------------------------------------------
# Single-word names
# ---------------------------------------------------------

@pytest.mark.parametrize("roster_name,participant_name", [
    ("Anvikara", PARTICIPANT_NAME),     # roster has a first name only
    ("Pellowarth", PARTICIPANT_NAME),   # ...or a surname only
    ("Anvikara Zelthorne", "Anvikara"), # participant record has a first name only
    ("Anvikara", "Anvikara"),
    ("Anvikra", PARTICIPANT_NAME),      # spelling variant of the one word
])
def test_a_single_word_name_links_when_that_word_matches(roster_name, participant_name):
    """No surname on one side, so nothing to disagree with: the
    single word matching a whole word on the other side is
    enough (see surname_corroborates())."""

    _assert_linked(_link(roster_name, participant_name))


def test_a_single_initial_never_links():

    assert roster_linker.surname_corroborates("A", PARTICIPANT_NAME) is False
    assert roster_linker.surname_corroborates(PARTICIPANT_NAME, "A") is False


def test_a_single_word_that_matches_nothing_does_not_corroborate():

    assert roster_linker.surname_corroborates("Zelthorne", PARTICIPANT_NAME) is False
    assert roster_linker.surname_corroborates("Anvikara Zelthorne", "Morvane") is False


def test_blank_names_never_corroborate():

    assert roster_linker.surname_corroborates("", PARTICIPANT_NAME) is False
    assert roster_linker.surname_corroborates(None, PARTICIPANT_NAME) is False


# ---------------------------------------------------------
# Manual overrides still resolve it, and keep the reason
# ---------------------------------------------------------

def test_an_override_links_a_surname_mismatch_and_keeps_the_reason_as_a_note():

    links = link_roster(
        [_roster_row("Anvikara Zelthorne")], _participants(),
        {SHARED_EMAIL: SHARED_EMAIL},
    )

    assert links[0].method == "manual_override"
    assert links[0].participant["id"] == 1
    assert "email matches, surname differs" in links[0].note.lower()
