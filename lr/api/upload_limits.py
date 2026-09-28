"""
=========================================================
Learning Report Automation

Module:
    upload_limits.py

Purpose:
    Size limits and filename handling for every file upload the
    API accepts (F1, F4 in REVIEW_2026-09.md).

    - MAX_UPLOAD_MB (default 20) caps the body of any multipart
      request - every upload endpoint, current or future, since
      they are all multipart. UploadSizeLimitMiddleware enforces
      it before Starlette parses the form, so an oversized upload
      is refused with 413 instead of first being spooled to disk
      and read into memory.

    - MAX_XLSX_UNCOMPRESSED_MB (default 200) caps the total
      uncompressed size an .xlsx declares, checked by
      check_xlsx_archive() before openpyxl/pandas ever open it.
      An .xlsx is a zip, so a small upload can otherwise expand
      to gigabytes while it is parsed (a zip bomb). The declared
      sizes are safe to trust: Python's zipfile never returns more
      bytes for a member than its declared file_size.

    - display_name() is the only thing an uploaded filename is
      ever used for. Uploads are stored under generated names, so
      a client-supplied name can't choose where a file lands.

    Both limits are read from the environment on every call, not
    at import, so changing one on Render takes effect on the next
    deploy without a code change, and tests can override them.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import json
import os
import zipfile
from pathlib import Path, PureWindowsPath

MAX_UPLOAD_MB_ENV = "MAX_UPLOAD_MB"
MAX_XLSX_UNCOMPRESSED_MB_ENV = "MAX_XLSX_UNCOMPRESSED_MB"

DEFAULT_MAX_UPLOAD_MB = 20
DEFAULT_MAX_XLSX_UNCOMPRESSED_MB = 200

_MB = 1024 * 1024


def _mb_setting(name: str, default: int) -> int:

    raw = os.environ.get(name, "").strip()

    if not raw:
        return default

    try:
        value = int(raw)
    except ValueError:
        raise RuntimeError(f"{name} must be a whole number of megabytes, got {raw!r}")

    if value <= 0:
        raise RuntimeError(f"{name} must be positive, got {value}")

    return value


def max_upload_mb() -> int:
    return _mb_setting(MAX_UPLOAD_MB_ENV, DEFAULT_MAX_UPLOAD_MB)


def max_upload_bytes() -> int:
    return max_upload_mb() * _MB


def max_xlsx_uncompressed_mb() -> int:
    return _mb_setting(MAX_XLSX_UNCOMPRESSED_MB_ENV, DEFAULT_MAX_XLSX_UNCOMPRESSED_MB)


def display_name(filename: str | None) -> str:
    """
    The last path component of a client-supplied filename, for
    showing back to the user and recording in batch history -
    never for building a path. PureWindowsPath splits on both "/"
    and "\\" and drops a drive ("C:"), so a Windows-style path
    reduces the same way a POSIX one does.
    """

    name = PureWindowsPath(filename or "").name

    return name or "upload"


def upload_suffix(filename: str | None) -> str:
    return Path(display_name(filename)).suffix.lower()


class UnsafeSpreadsheetError(Exception):
    """An .xlsx that must not be parsed - not a valid archive, or
    one that would decompress past MAX_XLSX_UNCOMPRESSED_MB."""


def check_xlsx_archive(path: Path, label: str) -> None:
    """
    Raises UnsafeSpreadsheetError unless `path` is a readable zip
    whose members declare no more than MAX_XLSX_UNCOMPRESSED_MB in
    total. Reads only the zip's central directory - nothing is
    decompressed here.
    """

    limit_mb = max_xlsx_uncompressed_mb()

    try:
        with zipfile.ZipFile(path) as archive:
            total = sum(member.file_size for member in archive.infolist())
    except (zipfile.BadZipFile, OSError):
        raise UnsafeSpreadsheetError(
            f"{label}: not a valid .xlsx file (it could not be opened as a spreadsheet)"
        )

    if total > limit_mb * _MB:
        raise UnsafeSpreadsheetError(
            f"{label}: this .xlsx would expand to {total // _MB} MB when opened, "
            f"over the {limit_mb} MB limit - refusing to parse it"
        )


class UploadTooLargeError(Exception):
    pass


def _too_large_message() -> str:
    return (
        f"Upload too large - the limit is {max_upload_mb()} MB per upload "
        f"(set by {MAX_UPLOAD_MB_ENV})."
    )


class UploadSizeLimitMiddleware:
    """
    Pure ASGI middleware, so it sees the request before anything
    reads its body. Applies to multipart/form-data requests only -
    JSON bodies are left alone. Refuses with 413 when the declared
    Content-Length is over the limit; when there is no
    Content-Length (chunked), counts bytes as they arrive and
    refuses as soon as the limit is passed.

    Registered inside CORSMiddleware (see lr/api/app.py), so the
    413 carries CORS headers and the frontend can show its message.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):

        if scope["type"] != "http" or not _is_multipart(scope):
            await self.app(scope, receive, send)
            return

        limit = max_upload_bytes()

        declared = _content_length(scope)

        if declared is not None and declared > limit:
            await _send_413(send)
            return

        received = 0
        exceeded = False
        replaced = False

        async def limited_receive():

            nonlocal received, exceeded

            message = await receive()

            if message["type"] == "http.request":
                received += len(message.get("body", b""))

                if received > limit:
                    exceeded = True
                    raise UploadTooLargeError()

            return message

        async def guarded_send(message):
            """Once the limit has been passed, whatever the app
            answers with (FastAPI turns the aborted body read into
            its own 400) is swapped for the 413."""

            nonlocal replaced

            if not exceeded:
                await send(message)
                return

            if message["type"] == "http.response.start" and not replaced:
                replaced = True
                await _send_413(send)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except UploadTooLargeError:
            if not replaced:
                await _send_413(send)


def _is_multipart(scope) -> bool:

    for key, value in scope.get("headers", []):
        if key == b"content-type":
            return value.split(b";", 1)[0].strip().lower() == b"multipart/form-data"

    return False


def _content_length(scope) -> int | None:

    for key, value in scope.get("headers", []):
        if key == b"content-length":
            try:
                return int(value)
            except ValueError:
                return None

    return None


async def _send_413(send) -> None:

    body = json.dumps({"detail": _too_large_message()}).encode("utf-8")

    await send({
        "type": "http.response.start",
        "status": 413,
        "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("ascii")),
        ],
    })
    await send({"type": "http.response.body", "body": body})
