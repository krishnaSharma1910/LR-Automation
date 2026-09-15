"""
lr/db/dataverse_reconciliation.py's diff(), against a real database
with a handful of throwaway rows covering each category. Read-only:
nothing under test writes to participants or companies.
"""

import csv
from pathlib import Path

import pytest
from sqlalchemy import select

from lr.db.dataverse_reconciliation import diff, load_extract
from lr.db.models import Company, Participant
from lr.db.session import get_session

EMAIL_PREFIX = "pytest.dvrecon."


def _row(email, name, group_type=100000002, is_test_data=False, record_id="r1"):
    return {
        "record_id": record_id,
        "email": email,
        "name": name,
        "modifiedon": "2026-09-01T00:00:00Z",
        "group_guid": "g1",
        "group_name": "Test Group",
        "group_type_int": group_type,
        "is_test_data": is_test_data,
        "extract_timestamp_utc": "2026-09-15T00:00:00Z",
    }


@pytest.fixture
def world():

    session = get_session()
    company_id = session.execute(select(Company.id).limit(1)).scalar_one()

    match = Participant(
        company_id=company_id, name="Pytest DVRecon Match",
        email=f"{EMAIL_PREFIX}match@example-test.com", is_active=True,
    )
    field_diff = Participant(
        company_id=company_id, name="Pytest DVRecon Postgres Name",
        email=f"{EMAIL_PREFIX}fielddiff@example-test.com", is_active=True,
    )
    inactive = Participant(
        company_id=company_id, name="Pytest DVRecon Inactive",
        email=f"{EMAIL_PREFIX}inactive@example-test.com", is_active=False,
    )
    session.add_all([match, field_diff, inactive])
    session.commit()

    yield session

    session.query(Participant).filter(
        Participant.email.like(f"{EMAIL_PREFIX}%")
    ).delete(synchronize_session=False)
    session.commit()
    session.close()


def _by_category(result):
    out = {}
    for item in result["items"]:
        out.setdefault(item["category"], []).append(item["email"])
    return out


def test_each_category_is_assigned_correctly(world):

    rows = [
        _row(f"{EMAIL_PREFIX}match@example-test.com", "Pytest DVRecon Match"),
        _row(f"{EMAIL_PREFIX}fielddiff@example-test.com", "Pytest DVRecon Different Name"),
        _row(f"{EMAIL_PREFIX}inactive@example-test.com", "Pytest DVRecon Inactive"),
        _row(f"{EMAIL_PREFIX}newperson@example-test.com", "Pytest DVRecon New"),
        _row(f"{EMAIL_PREFIX}istest@example-test.com", "Pytest DVRecon Test", is_test_data=True),
    ]

    result = diff(rows, world)
    by_category = _by_category(result)

    assert by_category["MATCH"] == [f"{EMAIL_PREFIX}match@example-test.com"]
    assert by_category["FIELD_DIFF"] == [f"{EMAIL_PREFIX}fielddiff@example-test.com"]
    assert by_category["INACTIVE_IN_POSTGRES"] == [f"{EMAIL_PREFIX}inactive@example-test.com"]
    assert by_category["DATAVERSE_ONLY"] == [f"{EMAIL_PREFIX}newperson@example-test.com"]
    assert by_category["TEST_DATA"] == [f"{EMAIL_PREFIX}istest@example-test.com"]

    # Postgres-only is never touched by anything in the extract.
    postgres_only_emails = set(by_category["POSTGRES_ONLY"])
    assert f"{EMAIL_PREFIX}match@example-test.com" not in postgres_only_emails
    assert f"{EMAIL_PREFIX}newperson@example-test.com" not in postgres_only_emails


def test_test_data_wins_over_a_real_looking_match(world):
    """A row marked is_test_data is never treated as reconciliation
    evidence, even if its email happens to match a real participant."""

    rows = [_row(f"{EMAIL_PREFIX}match@example-test.com", "Pytest DVRecon Match", is_test_data=True)]
    result = diff(rows, world)
    assert result["items"][0]["category"] == "TEST_DATA"


def test_duplicate_emails_in_the_extract_are_flagged():

    session = get_session()
    rows = [
        _row(f"{EMAIL_PREFIX}dup@example-test.com", "Pytest Dup A", record_id="d1"),
        _row(f"{EMAIL_PREFIX}dup@example-test.com", "Pytest Dup B", record_id="d2"),
    ]
    try:
        result = diff(rows, session)
        categories = [item["category"] for item in result["items"] if item["email"] == f"{EMAIL_PREFIX}dup@example-test.com"]
        assert "DUPLICATE_IN_DATAVERSE" in categories
    finally:
        session.close()


def test_a_non_company_group_is_noted_but_never_sets_company():

    session = get_session()
    rows = [_row(f"{EMAIL_PREFIX}custom@example-test.com", "Pytest Custom", group_type=100000002)]
    try:
        result = diff(rows, session)
        item = result["items"][0]
        assert any("NON_COMPANY_GROUP" in note for note in item["notes"])
    finally:
        session.close()


def test_report_is_deterministic_and_hashed(tmp_path):
    """Re-running against the same data produces the same hash - the
    apply path (when built) pins a decisions file to this value."""

    from lr.db.dataverse_reconciliation import run_diff

    extract_path = tmp_path / "extract.csv"
    with extract_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=[
            "record_id", "email", "name", "modifiedon", "group_guid",
            "group_name", "group_type_int", "is_test_data", "extract_timestamp_utc",
        ])
        writer.writeheader()
        writer.writerow({
            "record_id": "r1", "email": f"{EMAIL_PREFIX}hash@example-test.com",
            "name": "Pytest Hash", "modifiedon": "2026-09-01T00:00:00Z",
            "group_guid": "g1", "group_name": "Test Group", "group_type_int": "100000002",
            "is_test_data": "TRUE", "extract_timestamp_utc": "2026-09-15T00:00:00Z",
        })

    first = run_diff(extract_path, tmp_path / "report1.json")
    second = run_diff(extract_path, tmp_path / "report2.json")
    assert first["items_sha256"] == second["items_sha256"]


def test_load_extract_rejects_a_missing_column(tmp_path):

    bad = tmp_path / "bad.csv"
    bad.write_text("record_id,email\nr1,x@example.com\n", encoding="utf-8")

    with pytest.raises(ValueError):
        load_extract(bad)
