"""
=========================================================
Learning Report Automation

Module:
    test_reconciliation_report_patch.py

Purpose:
    An approve/reject reports which report file it patched, so the
    app can offer that report for download; nothing is reported
    when there is no file yet, and a failed patch is a warning.

Usage:
    pytest tests/test_reconciliation_report_patch.py -v

Author:
    Krishna Sharma
=========================================================
"""

from types import SimpleNamespace

from lr.api.services import reconciliation_service as service

COMPANY = SimpleNamespace(worksheet_name="CSGI")


class _Db:
    def get(self, model, key):
        return COMPANY


def _call(tmp_path, monkeypatch, filename="Learning_Report_Cohort6_Phase2_September2026.xlsx", patch=None):
    monkeypatch.setattr(service, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(service.LearningReport, "patch_participant_cell", patch or (lambda **kwargs: None))
    # Single-session column name; the session lookup needs a real
    # database (covered in tests/test_technology_sessions.py).
    monkeypatch.setattr(
        service, "label_for", lambda db, cycle_id, technology, session_date: technology.name
    )
    cycle = SimpleNamespace(
        id=237, month="September", year="2026", output_filename=filename,
        snapshot_status="none", latest_snapshot_version=None,
    )
    participant = SimpleNamespace(id=1, company_id=1, email="pooja.rai@varian.com")
    technology = SimpleNamespace(name="LMS", max_minutes=None)
    return service._patch_report_cell(_Db(), participant, technology, cycle, 0)


def test_a_patched_report_is_listed_for_download(tmp_path, monkeypatch):
    (tmp_path / "Learning_Report_Cohort6_Phase2_September2026.xlsx").write_bytes(b"x")

    report, warning = _call(tmp_path, monkeypatch)

    assert warning is None
    assert report == {
        "reporting_cycle_id": 237,
        "period": "September 2026",
        "output_filename": "Learning_Report_Cohort6_Phase2_September2026.xlsx",
    }


def test_no_report_file_yet_lists_nothing(tmp_path, monkeypatch):
    assert _call(tmp_path, monkeypatch) == (None, None)


def test_a_file_open_in_excel_is_a_warning_not_a_download(tmp_path, monkeypatch):
    (tmp_path / "Learning_Report_Cohort6_Phase2_September2026.xlsx").write_bytes(b"x")

    def locked(**kwargs):
        raise PermissionError

    report, warning = _call(tmp_path, monkeypatch, patch=locked)

    assert report is None
    assert "open in Excel" in warning
