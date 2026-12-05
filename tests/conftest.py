"""
tests/conftest.py — Shared fixtures for all tests.

Sets USE_FAKE_EMBEDDINGS=true and a temporary KB_DIR before any app import,
using setdefault where appropriate, and ensures tests never read the developer's
real .env file.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

# Set defaults before any app or settings import
os.environ.setdefault("USE_FAKE_EMBEDDINGS", "true")
os.environ.setdefault("KB_DIR", os.path.join(tempfile.gettempdir(), "claimladai_test_kb"))
os.environ.setdefault("ALLOWED_DOMAINS", "irdai.gov.in,cioins.co.in")

import pytest

from app.kb.settings import KBSettings, get_kb_settings


@pytest.fixture
def kb_settings(tmp_path) -> KBSettings:
    """Fixture that creates an isolated KBSettings instance without reading .env."""
    return KBSettings(
        _env_file=None,
        use_fake_embeddings=True,
        kb_dir=str(tmp_path / "kb"),
        allowed_domains="irdai.gov.in,cioins.co.in",
    )


@pytest.fixture(autouse=True)
def _kb_test_env(tmp_path, monkeypatch):
    """Ensure KB settings use fake embeddings and a temp directory.

    Sets environment variables and clears cache so tests never read the developer's
    real .env file.
    """
    kb_dir = str(tmp_path / "kb")
    monkeypatch.setenv("USE_FAKE_EMBEDDINGS", "true")
    monkeypatch.setenv("KB_DIR", kb_dir)
    monkeypatch.setenv("ALLOWED_DOMAINS", "irdai.gov.in,cioins.co.in")

    get_kb_settings.cache_clear()

    yield

    get_kb_settings.cache_clear()
