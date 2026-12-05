"""Shared bounded upload reading for API routes."""
from __future__ import annotations

from fastapi import UploadFile

from app.config import settings


async def read_upload(file: UploadFile) -> bytes:
    """Read at most the configured limit plus one byte, then close the upload."""
    try:
        return await file.read(settings.max_file_size_bytes + 1)
    finally:
        await file.close()
