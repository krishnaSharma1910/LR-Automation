"""
Render wipes data/output on every deploy, so after one every report
download 404'd ("Report file not found on disk") until someone
clicked Regenerate. A download now rebuilds a missing report from
the database when the month has a frozen roster snapshot, and says
why when it can't (the pre-snapshot June-August 2026 months).
"""

import pytest

import main
from lr.api.services import reporting_cycle_service
from lr.db.models import ReportingCycle
from lr.db.sandbox_session import get_sandbox_session
from tests.test_lms_report_picker import REPORT, _cell, _november, _sandbox, _update_cycle  # noqa: F401


@pytest.fixture(autouse=True)
def _output_dir(_sandbox, monkeypatch):  # noqa: F811 - after _sandbox sets main.OUTPUT_DIR
    monkeypatch.setattr(reporting_cycle_service, "OUTPUT_DIR", main.OUTPUT_DIR)


def _download(cycle_id):
    session = get_sandbox_session()
    try:
        return reporting_cycle_service.report_file_for_download(
            session, session.get(ReportingCycle, cycle_id)
        )
    finally:
        session.close()


def test_a_report_on_disk_is_served_as_it_is(tmp_path, monkeypatch):
    cycle_id = _november(tmp_path, monkeypatch)
    before = (main.OUTPUT_DIR / REPORT).read_bytes()

    assert _download(cycle_id) == (main.OUTPUT_DIR / REPORT).resolve()
    assert (main.OUTPUT_DIR / REPORT).read_bytes() == before


def test_a_missing_report_is_rebuilt_from_the_database(tmp_path, monkeypatch):
    cycle_id = _november(tmp_path, monkeypatch)
    (main.OUTPUT_DIR / REPORT).unlink()

    path = _download(cycle_id)

    assert path.is_file()
    assert _cell("ai") == 50
    assert _cell("cloud computing") == 60


def test_a_missing_pre_snapshot_report_says_it_cannot_be_rebuilt(tmp_path, monkeypatch):
    cycle_id = _november(tmp_path, monkeypatch)
    (main.OUTPUT_DIR / REPORT).unlink()
    _update_cycle(cycle_id, snapshot_status="none")

    with pytest.raises(reporting_cycle_service.ReportUnavailableError, match="can't be\\s+rebuilt"):
        _download(cycle_id)


def test_a_month_with_no_report_yet_says_so(tmp_path, monkeypatch):
    cycle_id = _november(tmp_path, monkeypatch)
    _update_cycle(cycle_id, output_filename=None)

    with pytest.raises(reporting_cycle_service.ReportUnavailableError, match="No report has been generated"):
        _download(cycle_id)
