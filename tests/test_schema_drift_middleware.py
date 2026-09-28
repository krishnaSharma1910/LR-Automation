"""
=========================================================
Learning Report Automation

Module:
    test_schema_drift_middleware.py

Purpose:
    F9 in REVIEW_2026-09.md - lr/api/app.py's schema-drift
    middleware and lr/db/schema_check.py:

    - the re-check runs off the event loop, and concurrent
      requests share one re-check (single-flight)
    - the check connects with a timeout
    - the 503 carries the same CORS headers as any response
    - an unreachable database is reported as unreachable, not as
      "never migrated" or "behind"
    - unchanged: behind -> 503, ahead -> allowed,
      SKIP_SCHEMA_DRIFT_CHECK read per request

    Nothing here touches a remote host. The "unreachable" cases use
    127.0.0.1: a closed port, and a local socket that accepts and
    then never answers.

Usage:
    pytest tests/test_schema_drift_middleware.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import asyncio
import socket
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient

import lr.api.app as app_module
from lr.api.app import SKIP_SCHEMA_DRIFT_CHECK_ENV, app
from lr.db.schema_check import SchemaStatus

ALLOWED_ORIGIN = "http://localhost:8000"  # always in the app's CORS allow-list


@pytest.fixture(autouse=True)
def _reset_app_state():
    yield
    app.state.schema_status = None
    app.state.schema_check_inflight = None
    engine_cache = getattr(app_module, "_schema_check_engine", None)
    if engine_cache is not None:
        engine_cache.cache_clear()


def _status(**overrides) -> SchemaStatus:
    fields = dict(ok=False, repo_head="head", db_version="old_rev", detail="still behind")
    fields.update(overrides)
    return SchemaStatus(**fields)


def _stay_failing(monkeypatch, status: SchemaStatus, delay: float = 0.0, calls=None):

    def fake_check(engine, *, is_postgres):
        if calls is not None:
            calls.append(time.monotonic())
        if delay:
            time.sleep(delay)
        return status

    monkeypatch.setattr(app_module, "check_schema_version", fake_check)


def _closed_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _run_with_database_url(monkeypatch, url: str, limit_seconds: float):
    """Runs the app's own schema check against `url` in a thread, so a
    check that hangs fails this test instead of hanging the suite."""

    monkeypatch.setattr(app_module, "DATABASE_URL", url)
    engine_cache = getattr(app_module, "_schema_check_engine", None)
    if engine_cache is not None:
        engine_cache.cache_clear()

    result = {}

    def run():
        result["status"] = app_module._run_schema_check()

    worker = threading.Thread(target=run, daemon=True)
    started = time.monotonic()
    worker.start()
    worker.join(limit_seconds)

    assert not worker.is_alive(), f"schema check still running after {limit_seconds}s"

    return result["status"], time.monotonic() - started


# ---------------------------------------------------------
# Off the event loop
# ---------------------------------------------------------

def test_a_slow_recheck_does_not_block_the_event_loop(monkeypatch):
    """The check is made to take 1.5 s (a blocking sleep, like a slow
    connect). While it runs, the event loop must keep turning: a
    50 ms asyncio.sleep in the same loop must not take anywhere
    near 1.5 s. The old middleware ran the check on the loop itself."""

    _stay_failing(monkeypatch, _status(), delay=1.5)
    app.state.schema_status = _status()

    async def run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:

            request = asyncio.create_task(http.get("/health"))

            # Measured from the very first yield: that's when the
            # request starts running, and when an on-loop check
            # would freeze the loop.
            worst = 0.0
            while not request.done():
                tick = time.monotonic()
                await asyncio.sleep(0.05)
                worst = max(worst, time.monotonic() - tick)

            return (await request), worst

    response, worst_tick = asyncio.run(run())

    assert response.status_code == 503
    assert worst_tick < 0.5, f"event loop stalled for {worst_tick:.2f}s"


def test_concurrent_requests_share_one_recheck(monkeypatch):

    calls = []
    _stay_failing(monkeypatch, _status(), delay=0.5, calls=calls)
    app.state.schema_status = _status()

    async def run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            return await asyncio.gather(*(http.get("/health") for _ in range(5)))

    responses = asyncio.run(run())

    assert [r.status_code for r in responses] == [503] * 5
    assert len(calls) == 1


def test_the_next_request_after_the_fix_still_heals_immediately(monkeypatch):
    """Single-flight must not turn into caching a failure: once a
    re-check has finished, the next request re-checks again."""

    calls = []
    results = iter([_status(), _status(ok=True, db_version="head", detail="at head")])

    def fake_check(engine, *, is_postgres):
        calls.append(1)
        return next(results)

    monkeypatch.setattr(app_module, "check_schema_version", fake_check)
    app.state.schema_status = _status()

    client = TestClient(app)

    assert client.get("/health").status_code == 503
    assert client.get("/health").status_code == 200
    assert len(calls) == 2


# ---------------------------------------------------------
# Connect timeout, and "unreachable" reported as such
# ---------------------------------------------------------

def test_a_database_that_never_answers_times_out(monkeypatch):
    """A local socket that accepts the TCP connection and then says
    nothing - what a stalled compute wake looks like to the driver.
    Without a connect timeout libpq waits indefinitely."""

    monkeypatch.setenv("SCHEMA_CHECK_CONNECT_TIMEOUT_SECONDS", "2")

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(5)
    port = listener.getsockname()[1]
    held = []

    def accept_and_stay_silent():
        while True:
            try:
                connection, _ = listener.accept()
            except OSError:
                return
            held.append(connection)

    threading.Thread(target=accept_and_stay_silent, daemon=True).start()

    try:
        status, took = _run_with_database_url(
            monkeypatch, f"postgresql://nobody@127.0.0.1:{port}/nothing", limit_seconds=15,
        )
    finally:
        listener.close()
        for connection in held:
            connection.close()

    assert status.ok is False
    assert status.unreachable is True
    assert took < 10, f"took {took:.1f}s"


def test_an_unreachable_database_is_not_reported_as_never_migrated(monkeypatch):

    status, _ = _run_with_database_url(
        monkeypatch, f"postgresql://nobody@127.0.0.1:{_closed_port()}/nothing", limit_seconds=15,
    )

    assert status.ok is False
    assert status.unreachable is True
    assert "unreachable" in status.detail.lower()
    assert "never migrated" not in status.detail
    assert "behind" not in status.detail.lower()
    # the driver's own message (host, port) stays in the server log
    assert "127.0.0.1" not in status.detail


def test_the_503_says_database_unreachable(monkeypatch):

    unreachable = _status(db_version=None, unreachable=True, detail="Database unreachable - test")
    _stay_failing(monkeypatch, unreachable)
    app.state.schema_status = unreachable

    response = TestClient(app).get("/health")

    assert response.status_code == 503
    assert response.json()["status"] == "database_unreachable"


def test_a_reachable_database_still_reports_never_migrated_and_behind():
    """The split must not swallow the two real drift answers: a
    reachable database with no alembic_version is still "never
    migrated", and one at a known older revision still "behind"."""

    from sqlalchemy import create_engine, text

    from lr.db.schema_check import check_schema_version

    engine = create_engine("sqlite:///:memory:")
    never = check_schema_version(engine, is_postgres=True)
    assert never.unreachable is False
    assert "never migrated" in never.detail

    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        connection.execute(text("INSERT INTO alembic_version VALUES ('5de8d3b7784e')"))

    behind = check_schema_version(engine, is_postgres=True)
    assert behind.unreachable is False
    assert behind.ok is False
    assert "BEHIND" in behind.detail


# ---------------------------------------------------------
# CORS on the 503
# ---------------------------------------------------------

@pytest.mark.parametrize("kind", ["behind", "unreachable"])
def test_the_503_carries_cors_headers(monkeypatch, kind):

    status = (
        _status() if kind == "behind"
        else _status(db_version=None, unreachable=True, detail="Database unreachable - test")
    )
    _stay_failing(monkeypatch, status)
    app.state.schema_status = status

    client = TestClient(app)

    blocked = client.get("/companies", headers={"Origin": ALLOWED_ORIGIN})

    assert blocked.status_code == 503
    assert blocked.headers.get("access-control-allow-origin") == ALLOWED_ORIGIN


def test_the_503_has_the_same_cors_headers_as_a_normal_response(monkeypatch):

    client = TestClient(app)

    app.state.schema_status = _status(ok=True, db_version="head", detail="ok")
    normal = client.get("/health", headers={"Origin": ALLOWED_ORIGIN})

    _stay_failing(monkeypatch, _status())
    app.state.schema_status = _status()
    blocked = client.get("/health", headers={"Origin": ALLOWED_ORIGIN})

    assert (normal.status_code, blocked.status_code) == (200, 503)

    def cors(response):
        return {k: v for k, v in response.headers.items() if k.startswith("access-control-")}

    assert cors(blocked) == cors(normal)
    assert cors(blocked)  # not vacuously equal


# ---------------------------------------------------------
# Unchanged behaviour
# ---------------------------------------------------------

def test_behind_is_still_a_503_schema_drift(monkeypatch):

    _stay_failing(monkeypatch, _status())
    app.state.schema_status = _status()

    response = TestClient(app).get("/companies")

    assert response.status_code == 503
    assert response.json()["status"] == "schema_drift"


def test_ahead_is_still_allowed(monkeypatch):

    ahead = _status(ok=True, db_version="some_future_rev", detail="ahead - not drift")
    _stay_failing(monkeypatch, ahead)
    app.state.schema_status = _status()

    response = TestClient(app).get("/health")

    assert response.status_code == 200
    assert response.json()["schema_version"] == "some_future_rev"


def test_the_skip_switch_is_read_on_every_request(monkeypatch):

    _stay_failing(monkeypatch, _status())
    app.state.schema_status = _status()

    client = TestClient(app)

    monkeypatch.setenv(SKIP_SCHEMA_DRIFT_CHECK_ENV, "true")
    assert client.get("/health").status_code == 200

    monkeypatch.delenv(SKIP_SCHEMA_DRIFT_CHECK_ENV)
    assert client.get("/health").status_code == 503

    monkeypatch.setenv(SKIP_SCHEMA_DRIFT_CHECK_ENV, "true")
    assert client.get("/health").status_code == 200
