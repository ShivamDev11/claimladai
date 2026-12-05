from __future__ import annotations

import asyncio
import logging
from io import BytesIO

from fastapi.testclient import TestClient
from starlette.requests import Request
from starlette.datastructures import UploadFile

from app.config import settings
from app.main import _read_upload, _unhandled_exception_handler, app


def test_configured_frontend_origin_can_call_api():
    origin = settings.frontend_origins.split(",")[0].strip()
    response = TestClient(app).get("/health", headers={"Origin": origin})

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin


def test_upload_reader_stops_after_limit_and_closes_file():
    oversized_file = UploadFile(
        filename="large.pdf",
        file=BytesIO(b"x" * (settings.max_file_size_bytes + 100)),
    )

    uploaded_bytes = asyncio.run(_read_upload(oversized_file))

    assert len(uploaded_bytes) == settings.max_file_size_bytes + 1
    assert oversized_file.file.closed


def test_unhandled_exception_log_omits_sensitive_exception_message(caplog):
    request = Request({
        "type": "http",
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/synthetic",
        "raw_path": b"/synthetic",
        "query_string": b"",
        "headers": [],
        "server": ("testserver", 80),
        "client": ("testclient", 50000),
    })

    with caplog.at_level(logging.ERROR, logger="app.main"):
        response = asyncio.run(
            _unhandled_exception_handler(
                request,
                RuntimeError("SYNTHETIC_PRIVATE_DOCUMENT_SENTINEL"),
            )
        )

    assert response.status_code == 500
    assert "SYNTHETIC_PRIVATE_DOCUMENT_SENTINEL" not in caplog.text
