"""
=========================================================
Learning Report Automation

Module:
    test_upload_hardening.py

Purpose:
    Upload hardening from REVIEW_2026-09.md:

    - F1  an uploaded filename never decides where a file is
          written (lr/api/services/file_processing_service.py)
    - F4  every upload is size-capped, and an .xlsx that would
          decompress past its limit is refused before parsing
          (lr/api/upload_limits.py)
    - F10 the two batch upload handlers don't block the event
          loop (lr/api/routers/batch.py)
    - F23 the Deep Mentoring workbook's temp file is removed
          even when the export fails (lr/api/routers/deep_mentoring.py)

    The pipeline itself (main.py) is replaced by a recording
    stand-in wherever a test is about staging rather than
    processing, so these run against any database without
    needing report templates or seeded cycles. All data here is
    synthetic.

Usage:
    pytest tests/test_upload_hardening.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import asyncio
import inspect
import io
import re
import time
import uuid
import zipfile
from pathlib import Path

import httpx
import openpyxl
import pytest
from fastapi import FastAPI, UploadFile
from fastapi.testclient import TestClient

import main as pipeline
from config.settings import UPLOAD_DIR
from lr.api.app import app
from lr.api.routers import batch as batch_router
from lr.api.routers import deep_mentoring as deep_mentoring_router
from lr.api.upload_limits import (
    MAX_UPLOAD_MB_ENV,
    MAX_XLSX_UNCOMPRESSED_MB_ENV,
    UnsafeSpreadsheetError,
    UploadSizeLimitMiddleware,
    check_xlsx_archive,
    max_upload_bytes,
)
from lr.db import user_admin
from lr.db.models import BatchRun, BatchRunFile, User
from lr.db.session import get_session

client = TestClient(app)

ADMIN_EMAIL = "pytest.uploads.admin@nasscomfoundation.org"
PASSWORD = "PytestUploadsOnly123!"

CSV_BYTES = b"col_a,col_b\n1,2\n"

STAGED_NAME = re.compile(r"^\d{4}_[0-9a-f]{32}\.(csv|xlsx)$")

MB = 1024 * 1024

UPLOAD_ENDPOINTS = [
    ("/batch/files/process", "file"),
    ("/batch/files/process-batch", "files"),
    ("/deep-mentoring/groups/1/sessions/1/attendance", "file"),
]


def _delete_account() -> None:
    session = get_session()
    session.query(User).filter_by(email=ADMIN_EMAIL).delete()
    session.commit()
    session.close()


@pytest.fixture(scope="module")
def auth():

    _delete_account()

    session = get_session()
    _, error = user_admin.create_user(session, ADMIN_EMAIL, PASSWORD, role="admin")
    session.close()
    assert error is None, error

    response = client.post("/auth/login", json={"email": ADMIN_EMAIL, "password": PASSWORD})
    assert response.status_code == 200, response.text

    yield {"Authorization": f"Bearer {response.json()['access_token']}"}

    _delete_account()


def _upload_dir_contents() -> set[str]:
    return {str(path) for path in UPLOAD_DIR.rglob("*")}


def _xlsx_bytes() -> bytes:
    workbook = openpyxl.Workbook()
    workbook.active["A1"] = "synthetic"
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _expanding_xlsx_bytes(uncompressed_mb: int) -> bytes:
    """A small zip whose one member declares uncompressed_mb of
    zeros - a scaled-down zip bomb (a few KB on the wire)."""

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("xl/worksheets/sheet1.xml", b"\0" * (uncompressed_mb * MB))
    return buffer.getvalue()


def _refuse_to_parse(*args, **kwargs):
    raise AssertionError("the pipeline must not be reached for this upload")


# ---------------------------------------------------------
# F1 - the client's filename never becomes a path
# ---------------------------------------------------------

def _hostile_names(tmp_path: Path, marker: str) -> dict[str, str]:
    """uploaded filename -> the display name it must reduce to"""

    return {
        f"../../{marker}-relative.csv": f"{marker}-relative.csv",
        str(tmp_path / f"{marker}-absolute.csv"): f"{marker}-absolute.csv",
        f"..\\..\\{marker}-windows.csv": f"{marker}-windows.csv",
        f"C:\\Users\\someone\\{marker}-drive.csv": f"{marker}-drive.csv",
    }


def test_batch_upload_names_never_choose_where_files_land(auth, tmp_path, monkeypatch):

    marker = f"pytest-{uuid.uuid4().hex[:8]}"
    names = _hostile_names(tmp_path, marker)
    seen = {}

    def fake_run_batch(folder, display_names=None, **kwargs):
        folder = Path(folder)
        seen["folder"] = folder.resolve()
        seen["files"] = sorted(path.resolve() for path in folder.iterdir())
        seen["display_names"] = dict(display_names or {})
        return []

    monkeypatch.setattr(pipeline, "run_batch", fake_run_batch)

    before = _upload_dir_contents()

    response = client.post(
        "/batch/files/process-batch",
        headers=auth,
        files=[("files", (name, CSV_BYTES, "text/csv")) for name in names],
    )

    assert response.status_code == 200, response.text

    # Every file the pipeline saw sits directly in this request's
    # own folder under UPLOAD_DIR, under a generated name.
    assert seen["folder"].parent == UPLOAD_DIR.resolve()
    assert len(seen["files"]) == len(names)
    for path in seen["files"]:
        assert path.parent == seen["folder"]
        assert STAGED_NAME.match(path.name), path.name

    # The original names survive only as labels, reduced to their
    # last component whichever separator they used.
    assert sorted(seen["display_names"].values()) == sorted(names.values())

    # Nothing was written where the hostile names pointed, and
    # nothing at all is left behind once the request is over.
    assert not (tmp_path / f"{marker}-absolute.csv").exists()
    assert not (UPLOAD_DIR / f"{marker}-relative.csv").exists()
    assert not (UPLOAD_DIR.parent / f"{marker}-relative.csv").exists()
    assert _upload_dir_contents() == before


@pytest.mark.parametrize("kind", ["relative", "absolute", "windows", "drive"])
def test_single_upload_names_never_choose_where_files_land(auth, tmp_path, monkeypatch, kind):

    marker = f"pytest-{uuid.uuid4().hex[:8]}"
    uploaded, expected = next(
        (name, shown) for name, shown in _hostile_names(tmp_path, marker).items()
        if shown.endswith(f"-{kind}.csv")
    )
    seen = {}

    def fake_detect(path):
        seen["path"] = Path(path).resolve()
        seen["existed"] = Path(path).is_file()
        return "unknown"

    monkeypatch.setattr(pipeline, "detect_report_type", fake_detect)

    before = _upload_dir_contents()

    response = client.post(
        "/batch/files/process", headers=auth,
        files={"file": (uploaded, CSV_BYTES, "text/csv")},
    )

    assert response.status_code == 200, response.text
    assert response.json()["file_name"] == expected

    assert seen["existed"]
    assert seen["path"].parent == UPLOAD_DIR.resolve()
    assert STAGED_NAME.match(seen["path"].name), seen["path"].name

    assert not seen["path"].exists()
    assert not (tmp_path / expected).exists()
    assert _upload_dir_contents() == before


def test_original_names_still_reach_results_and_batch_history(auth):
    """Through the REAL run_batch(): storing under generated names
    must not change what the user sees in the response or in
    /batch/runs history."""

    shown = f"pytest-upload-{uuid.uuid4().hex[:8]}.csv"

    response = client.post(
        "/batch/files/process-batch", headers=auth,
        files=[("files", (f"..\\somewhere\\{shown}", CSV_BYTES, "text/csv"))],
    )

    session = get_session()
    try:
        assert response.status_code == 200, response.text
        assert [row["file"] for row in response.json()["results"]] == [shown]

        rows = session.query(BatchRunFile).filter_by(file_name=shown).all()
        assert len(rows) == 1
    finally:
        run_ids = [
            row.batch_run_id
            for row in session.query(BatchRunFile).filter_by(file_name=shown)
        ]
        session.query(BatchRunFile).filter(BatchRunFile.batch_run_id.in_(run_ids)).delete(
            synchronize_session=False
        )
        session.query(BatchRun).filter(BatchRun.id.in_(run_ids)).delete(
            synchronize_session=False
        )
        session.commit()
        session.close()


# ---------------------------------------------------------
# Same name twice in one batch - refused, not processed twice
# ---------------------------------------------------------

@pytest.mark.parametrize("second_name", [
    "attendance.csv",
    "Attendance.CSV",
    "C:\\Users\\someone\\attendance.csv",
    "../elsewhere/attendance.csv",
], ids=["identical", "case-variant", "windows-path", "relative-path"])
def test_two_files_with_one_name_in_a_batch_are_a_400(auth, monkeypatch, second_name):
    """Since uploads are staged under generated names, two files
    called the same thing would BOTH reach run_batch() - before that
    they overwrote each other on disk and only the second was ever
    processed. Attendance rows are upserts so a repeat can't add
    minutes twice, but two different files sharing a name would be
    resolved silently by sort order, so the batch is refused whole:
    nothing staged, nothing processed, no batch-history row."""

    def refuse(*args, **kwargs):
        raise AssertionError("run_batch must not be reached for a duplicate-name batch")

    monkeypatch.setattr(pipeline, "run_batch", refuse)

    session = get_session()
    runs_before = session.query(BatchRun).count()
    session.close()
    before = _upload_dir_contents()

    response = client.post(
        "/batch/files/process-batch", headers=auth,
        files=[
            ("files", ("attendance.csv", CSV_BYTES, "text/csv")),
            ("files", (second_name, b"col_a,col_b\n9,9\n", "text/csv")),
        ],
    )

    assert response.status_code == 400, response.text
    assert "attendance" in response.json()["detail"].lower()
    assert "nothing was processed" in response.json()["detail"]
    assert _upload_dir_contents() == before

    session = get_session()
    assert session.query(BatchRun).count() == runs_before
    session.close()


def test_the_same_name_in_two_separate_batches_is_fine(auth, monkeypatch):
    """The refusal is per batch: re-uploading a file with the same
    name later (or the next month) is an ordinary, separate request."""

    calls = []

    def fake_run_batch(folder, display_names=None, **kwargs):
        calls.append(sorted((display_names or {}).values()))
        return []

    monkeypatch.setattr(pipeline, "run_batch", fake_run_batch)

    for _ in range(2):
        response = client.post(
            "/batch/files/process-batch", headers=auth,
            files=[("files", ("attendance.csv", CSV_BYTES, "text/csv"))],
        )
        assert response.status_code == 200, response.text

    assert calls == [["attendance.csv"], ["attendance.csv"]]


# ---------------------------------------------------------
# F4 - size limit on every upload endpoint
# ---------------------------------------------------------

def test_the_default_limit_is_20_mb(monkeypatch):
    monkeypatch.delenv(MAX_UPLOAD_MB_ENV, raising=False)
    assert max_upload_bytes() == 20 * MB


@pytest.mark.parametrize("path,field", UPLOAD_ENDPOINTS)
def test_an_upload_over_the_limit_is_a_413_on_every_endpoint(auth, monkeypatch, path, field):

    monkeypatch.setenv(MAX_UPLOAD_MB_ENV, "1")
    monkeypatch.setattr(pipeline, "detect_report_type", _refuse_to_parse)
    monkeypatch.setattr(pipeline, "run_batch", _refuse_to_parse)

    before = _upload_dir_contents()

    response = client.post(
        path, headers=auth,
        files=[(field, ("big.csv", b"x" * (MB + MB // 2), "text/csv"))],
    )

    assert response.status_code == 413, response.text
    assert "1 MB" in response.json()["detail"]
    assert _upload_dir_contents() == before


def test_an_upload_under_the_limit_still_goes_through(auth, monkeypatch):

    monkeypatch.setenv(MAX_UPLOAD_MB_ENV, "1")
    monkeypatch.setattr(pipeline, "detect_report_type", lambda path: "unknown")

    response = client.post(
        "/batch/files/process", headers=auth,
        files={"file": ("small.csv", b"x" * (MB // 2), "text/csv")},
    )

    assert response.status_code == 200, response.text


def test_the_413_carries_cors_headers(monkeypatch):
    """Without them the browser hides the response, and the upload
    page shows a generic network error instead of the limit."""

    monkeypatch.setenv(MAX_UPLOAD_MB_ENV, "1")

    response = client.post(
        "/batch/files/process",
        headers={"Origin": "http://localhost:8000"},
        files={"file": ("big.csv", b"x" * (2 * MB), "text/csv")},
    )

    assert response.status_code == 413
    assert response.headers.get("access-control-allow-origin") == "http://localhost:8000"


def test_an_upload_with_no_content_length_is_still_capped(monkeypatch):
    """A chunked request declares no size, so the middleware has to
    count what actually arrives. Driven at the ASGI level, since
    test clients always send a Content-Length."""

    monkeypatch.setenv(MAX_UPLOAD_MB_ENV, "1")

    reached = []
    inner = FastAPI()

    @inner.post("/upload")
    def upload(file: UploadFile):
        reached.append(file.filename)
        return {"ok": True}

    guarded = UploadSizeLimitMiddleware(inner)

    boundary = "pytestboundary"
    head = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
        f"filename=\"big.csv\"\r\nContent-Type: text/csv\r\n\r\n"
    ).encode()
    chunk = b"x" * (256 * 1024)
    chunks = [head] + [chunk] * 8 + [f"\r\n--{boundary}--\r\n".encode()]

    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": "POST", "scheme": "http", "path": "/upload", "raw_path": b"/upload",
        "query_string": b"", "root_path": "", "server": ("test", 80), "client": ("test", 1),
        "headers": [(b"content-type", f"multipart/form-data; boundary={boundary}".encode())],
    }

    async def run():
        pending = list(chunks)
        sent = []

        async def receive():
            if pending:
                body = pending.pop(0)
                return {"type": "http.request", "body": body, "more_body": bool(pending)}
            return {"type": "http.disconnect"}

        async def send(message):
            sent.append(message)

        await guarded(scope, receive, send)
        return sent

    sent = asyncio.run(run())

    starts = [m for m in sent if m["type"] == "http.response.start"]
    assert [m["status"] for m in starts] == [413]
    assert reached == []


# ---------------------------------------------------------
# F4 - .xlsx zip-bomb guard
# ---------------------------------------------------------

@pytest.mark.parametrize("path,field", UPLOAD_ENDPOINTS[:2])
def test_an_xlsx_that_expands_past_the_limit_is_refused_before_parsing(auth, monkeypatch, path, field):

    monkeypatch.setenv(MAX_XLSX_UNCOMPRESSED_MB_ENV, "2")
    monkeypatch.setattr(pipeline, "detect_report_type", _refuse_to_parse)
    monkeypatch.setattr(pipeline, "run_batch", _refuse_to_parse)

    payload = _expanding_xlsx_bytes(uncompressed_mb=3)
    assert len(payload) < 100 * 1024  # tiny on the wire - that's the point

    before = _upload_dir_contents()

    response = client.post(
        path, headers=auth,
        files=[(field, ("expands.xlsx", payload, "application/octet-stream"))],
    )

    assert response.status_code == 400, response.text
    assert "expands.xlsx" in response.json()["detail"]
    assert "2 MB limit" in response.json()["detail"]
    assert _upload_dir_contents() == before


@pytest.mark.parametrize("path,field", UPLOAD_ENDPOINTS[:2])
def test_an_xlsx_that_is_not_a_spreadsheet_is_a_400_not_a_500(auth, path, field):

    response = client.post(
        path, headers=auth,
        files=[(field, ("broken.xlsx", b"this is not a zip archive", "application/octet-stream"))],
    )

    assert response.status_code == 400, response.text
    assert "not a valid .xlsx" in response.json()["detail"]


def test_a_normal_xlsx_passes_the_guard(tmp_path, monkeypatch):
    monkeypatch.delenv(MAX_XLSX_UNCOMPRESSED_MB_ENV, raising=False)
    path = tmp_path / "normal.xlsx"
    path.write_bytes(_xlsx_bytes())
    check_xlsx_archive(path, "normal.xlsx")


def test_the_guard_reads_declared_sizes_without_decompressing(tmp_path, monkeypatch):
    monkeypatch.setenv(MAX_XLSX_UNCOMPRESSED_MB_ENV, "2")
    path = tmp_path / "expands.xlsx"
    path.write_bytes(_expanding_xlsx_bytes(uncompressed_mb=3))
    with pytest.raises(UnsafeSpreadsheetError):
        check_xlsx_archive(path, "expands.xlsx")


# ---------------------------------------------------------
# F10 - a slow upload doesn't block other requests
# ---------------------------------------------------------

def test_the_batch_handlers_are_plain_functions():
    """FastAPI runs a plain `def` handler in its threadpool and an
    `async def` one on the event loop itself."""

    assert not inspect.iscoroutinefunction(batch_router.process_file)
    assert not inspect.iscoroutinefunction(batch_router.process_file_batch)


def test_a_slow_batch_upload_does_not_block_other_requests(auth, monkeypatch):
    """The pipeline is made to take 2 seconds (a blocking sleep, as
    the real synchronous pipeline would). While it runs, /health
    must still answer promptly. With the old `async def` handler
    the sleep ran on the event loop, and /health waited for it."""

    pipeline_seconds = 2.0

    def slow_run_batch(folder, display_names=None, **kwargs):
        time.sleep(pipeline_seconds)
        return []

    monkeypatch.setattr(pipeline, "run_batch", slow_run_batch)

    async def run():

        transport = httpx.ASGITransport(app=app)

        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:

            started = time.monotonic()

            upload = asyncio.create_task(http.post(
                "/batch/files/process-batch", headers=auth,
                files=[("files", ("slow.csv", CSV_BYTES, "text/csv"))],
            ))

            await asyncio.sleep(0.3)

            health = await http.get("/health")
            health_done = time.monotonic() - started
            upload_still_running = not upload.done()

            upload_response = await upload

        return health, health_done, upload_still_running, upload_response

    health, health_done, upload_still_running, upload_response = asyncio.run(run())

    assert health.status_code == 200
    assert upload_response.status_code == 200, upload_response.text
    assert upload_still_running
    assert health_done < pipeline_seconds - 0.5, f"/health took {health_done:.2f}s"


# ---------------------------------------------------------
# F23 - workbook temp file removed when the export fails
# ---------------------------------------------------------

def test_the_workbook_temp_file_is_removed_when_the_export_fails(auth, monkeypatch):

    seen = {}

    def failing_export(db, output_path):
        seen["path"] = Path(output_path)
        seen["existed"] = Path(output_path).exists()
        raise RuntimeError("synthetic export failure")

    monkeypatch.setattr(deep_mentoring_router, "export_workbook", failing_export)

    failing_client = TestClient(app, raise_server_exceptions=False)
    response = failing_client.get("/deep-mentoring/workbook", headers=auth)

    assert response.status_code == 500
    assert seen["existed"]
    assert not seen["path"].exists()
