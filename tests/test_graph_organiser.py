"""
=========================================================
Learning Report Automation

Module:
    test_graph_organiser.py

Purpose:
    GRAPH_ORGANISER_ID must be a GUID - Graph's onlineMeetings
    calls reject a UPN with 400 under application permissions, so
    an email pasted into it fails here with a message that says
    so, before any Graph call.

Usage:
    pytest tests/test_graph_organiser.py -v

Author:
    Krishna Sharma
=========================================================
"""

import pytest

from lr.graph.organiser import (
    OrganiserNotConfiguredError,
    organiser_id,
    organiser_upn,
)

GUID = "64398DC5-435c-4bbe-adf9-6be92b5b2d8b"


def test_a_guid_is_accepted_and_trimmed(monkeypatch):
    monkeypatch.setenv("GRAPH_ORGANISER_ID", f"  {GUID} ")
    assert organiser_id() == GUID


def test_an_email_in_the_id_variable_is_refused_with_a_reason(monkeypatch):
    monkeypatch.setenv("GRAPH_ORGANISER_ID", "organiser@example.com")
    with pytest.raises(OrganiserNotConfiguredError, match="Entra object ID"):
        organiser_id()


@pytest.mark.parametrize("variable,read", [
    ("GRAPH_ORGANISER_ID", organiser_id),
    ("GRAPH_ORGANISER_UPN", organiser_upn),
])
def test_unset_is_refused(monkeypatch, variable, read):
    monkeypatch.delenv(variable, raising=False)
    with pytest.raises(OrganiserNotConfiguredError, match=f"{variable} is not set"):
        read()
