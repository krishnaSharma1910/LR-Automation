"""
=========================================================
Learning Report Automation

Module:
    test_beta_report_routes.py

Purpose:
    End-to-end test of the "Roster Snapshots (Beta)" dashboard
    page's backend (ROSTER_SNAPSHOTS.md Phase 4) through the real
    HTTP API, using the sandbox exclusively. Covers exactly the
    click-through Phase 4 asks for: upload attendance for a
    cycle, deactivate someone, upload a second cycle and confirm
    they're correctly excluded from it (while the first cycle -
    read again - still shows them), then Regenerate and confirm
    the file is rebuilt from the database alone.

Usage:
    pytest tests/test_beta_report_routes.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import io

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from config.settings import OUTPUT_DIR
from lr.api.app import app
from lr.db import user_admin
from lr.db.models import Company, Participant
from lr.db.sandbox_seed import seed_sandbox
from lr.db.sandbox_session import get_sandbox_session
from lr.db.session import get_session
from lr.reports.company_report import CompanyReport

client = TestClient(app)

TEST_USER_EMAIL = "pytest.beta.report.tests@nasscomfoundation.org"
TEST_USER_PASSWORD = "PytestBetaReportTestingOnly123!"


@pytest.fixture(scope="module", autouse=True)
def _authenticated_client():

    session = get_session()
    user_admin.create_user(session, TEST_USER_EMAIL, TEST_USER_PASSWORD)
    session.close()

    response = client.post(
        "/auth/login",
        json={"email": TEST_USER_EMAIL, "password": TEST_USER_PASSWORD},
    )
    assert response.status_code == 200, response.text

    client.headers.update(
        {"Authorization": f"Bearer {response.json()['access_token']}"}
    )


@pytest.fixture(autouse=True)
def _fresh_sandbox():
    seed_sandbox()


def _upload_csv(cohort, phase, month, year, technology_id, csv_text):
    return client.post(
        "/beta/reporting-cycles/upload",
        data={
            "cohort": cohort,
            "phase": phase,
            "month": month,
            "year": year,
            "technology_id": str(technology_id),
        },
        files={"file": ("attendance.csv", io.BytesIO(csv_text.encode()), "text/csv")},
    )


def _technology_id(name: str) -> int:
    response = client.get("/beta/technologies")
    assert response.status_code == 200
    match = next(t for t in response.json() if t["name"] == name)
    return match["id"]


def test_upload_generates_a_downloadable_workbook_and_never_touches_production():
    before = _production_snapshot()

    cc_id = _technology_id("Cloud Computing")

    response = _upload_csv(
        "6", "2", "June", "2026", cc_id,
        "email,minutes\n"
        "asha.menon@aon-seed.example,45\n"
        "rohit.verma@aon-seed.example,30\n",
    )
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["matched_count"] == 2
    assert body["unmatched_emails"] == []
    assert "Aon" in body["processed_companies"]

    cycle_id = body["reporting_cycle"]["id"]
    output_filename = body["reporting_cycle"]["output_filename"]
    assert output_filename.startswith("beta/BETA_")

    download = client.get(f"/beta/reporting-cycles/{cycle_id}/download")
    assert download.status_code == 200
    assert download.headers["content-type"].startswith("application/vnd")

    # The file genuinely lives under OUTPUT_DIR/beta, not mixed in
    # with real production output.
    assert (OUTPUT_DIR / output_filename).is_file()
    assert (OUTPUT_DIR / output_filename).parent.name == "beta"

    assert _production_snapshot() == before


def test_unmatched_and_inactive_emails_are_reported_not_silently_dropped():
    cc_id = _technology_id("Cloud Computing")

    session = get_sandbox_session()
    karan = session.query(Participant).filter_by(
        email="karan.malhotra@aon-seed.example"
    ).one()
    assert karan.is_active is False  # seeded inactive
    session.close()

    response = _upload_csv(
        "6", "2", "June", "2026", cc_id,
        "email,minutes\n"
        "asha.menon@aon-seed.example,45\n"
        "karan.malhotra@aon-seed.example,60\n"  # inactive - excluded
        "nobody@nowhere.example,10\n",           # doesn't exist at all
    )
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["matched_count"] == 1
    assert set(body["unmatched_emails"]) == {
        "karan.malhotra@aon-seed.example", "nobody@nowhere.example",
    }


def test_dropout_between_two_cycles_and_regenerate_reproduces_the_first(tmp_path):
    """
    The exact click-through Phase 4 asks for: upload cycle 1,
    deactivate someone, upload cycle 2 and confirm they're
    excluded from it, then Regenerate cycle 1 and confirm they're
    STILL there - a frozen snapshot never changes retroactively.
    """

    cc_id = _technology_id("Cloud Computing")

    june = _upload_csv(
        "6", "2", "June", "2026", cc_id,
        "email,minutes\n"
        "rohit.verma@aon-seed.example,50\n"
        "asha.menon@aon-seed.example,40\n",
    ).json()

    # Rohit drops out before August's cycle is ever touched.
    deactivate = client.post(
        f"/beta/participants/{_participant_id('rohit.verma@aon-seed.example')}"
        f"/deactivate",
        params={"changed_by": "pytest", "reason": "left the program"},
    )
    assert deactivate.status_code == 200, deactivate.text

    august = _upload_csv(
        "6", "2", "August", "2026", cc_id,
        "email,minutes\n"
        "asha.menon@aon-seed.example,60\n",
    ).json()

    august_workbook = load_workbook(
        OUTPUT_DIR / august["reporting_cycle"]["output_filename"]
    )
    august_rows = CompanyReport.get_participant_rows(
        august_workbook["Aon"],
        CompanyReport.get_column_mapping(august_workbook["Aon"]),
    )
    assert "rohit.verma@aon-seed.example" not in august_rows
    assert "priya.nair@aon-seed.example" in august_rows  # still active

    # Regenerate June - the cycle Rohit was captured into BEFORE he
    # dropped out. He must still be there; this is the whole point
    # of a frozen snapshot. This also proves upload_attendance()
    # actually persisted AttendanceRecord rows (not just Excel
    # cells) - regenerate_cycle() rebuilds purely from the
    # database, so a wrong/missing DB write would show up here as
    # zero applied records or a blank cell, not as an exception.
    june_cycle_id = june["reporting_cycle"]["id"]
    regenerate = client.post(f"/beta/reporting-cycles/{june_cycle_id}/regenerate")
    assert regenerate.status_code == 200, regenerate.text
    summary = regenerate.json()
    # Every active sandbox participant gets a written record
    # (Present/Absent/Ignored), not just the two who were in the
    # CSV - matching write_attendance()'s real "one record per
    # active participant" behavior.
    assert summary["attendance_records_applied"] > 2

    june_workbook = load_workbook(
        OUTPUT_DIR / june["reporting_cycle"]["output_filename"]
    )
    june_column_map = CompanyReport.get_column_mapping(june_workbook["Aon"])
    june_rows = CompanyReport.get_participant_rows(
        june_workbook["Aon"], june_column_map
    )
    assert "rohit.verma@aon-seed.example" in june_rows

    cc_column = CompanyReport.find_technology_column(june_column_map, "Cloud Computing")
    rohit_row = june_rows["rohit.verma@aon-seed.example"]
    asha_row = june_rows["asha.menon@aon-seed.example"]
    assert june_workbook["Aon"].cell(row=rohit_row, column=cc_column).value == 50
    assert june_workbook["Aon"].cell(row=asha_row, column=cc_column).value == 40


def test_regenerate_without_prior_upload_is_rejected():
    session = get_sandbox_session()
    from lr.db import write_path
    cycle, _ = write_path.get_or_create_reporting_cycle(
        session, cohort="6", phase="2", month="September", year="2026"
    )
    session.close()

    response = client.post(f"/beta/reporting-cycles/{cycle.id}/regenerate")
    assert response.status_code == 400


def test_reset_endpoint_reseeds_the_sandbox():
    response = client.post("/beta/reset")
    assert response.status_code == 200

    participants = client.get("/beta/participants", params={"page_size": 100})
    assert participants.status_code == 200
    assert participants.json()["total"] == 11


def _participant_id(email: str) -> int:
    session = get_sandbox_session()
    participant = session.query(Participant).filter_by(email=email).one()
    session.close()
    return participant.id


def _production_snapshot():
    session = get_session()
    snapshot = (
        session.query(Participant).count(),
        session.query(Company).count(),
    )
    session.close()
    return snapshot
