"""Access to the application's existing Gemini configuration."""
from __future__ import annotations

from app.config import Settings, settings


def get_analyzer_settings() -> Settings:
    """Return the shared application settings; no analyzer-specific credentials."""
    return settings
