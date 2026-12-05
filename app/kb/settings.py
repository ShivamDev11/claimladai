"""
app/kb/settings.py — KB-specific settings, loaded lazily.

Importing this module does NOT trigger validation.  Call ``get_kb_settings()``
when you actually need the values.
"""
from __future__ import annotations

import os
from functools import lru_cache
from typing import List, Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class KBSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Embedding model — required unless USE_FAKE_EMBEDDINGS is true
    embed_model: Optional[str] = Field(
        default=None,
        description="Gemini embedding model name (required unless USE_FAKE_EMBEDDINGS=true)",
    )
    embed_dimensions: Optional[int] = Field(
        default=None,
        description="Optional embedding output dimensionality (unset = model default)",
    )
    use_fake_embeddings: bool = Field(
        default=False,
        description="Use deterministic hash-based embeddings (no API calls)",
    )

    # Directories
    kb_dir: str = Field(default="data/kb", description="Root directory for KB data")

    # Olostep (optional)
    olostep_api_key: Optional[str] = Field(
        default=None,
        description="Olostep API key for web page fetching (optional)",
    )

    # Domain allow-list
    allowed_domains: str = Field(
        default="irdai.gov.in,cioins.co.in,transactions.nivabupa.com",
        description="Comma-separated allowed domains for source URLs",
    )

    # Gemini API key — reuse the same env var as Module 1
    gemini_api_key: Optional[str] = Field(
        default=None,
        description="Google Gemini API key (needed for real embeddings)",
    )

    # Embedding batch size
    embed_batch_size: int = Field(default=32, description="Batch size for embedding requests")

    @field_validator("embed_model", mode="after")
    @classmethod
    def _require_model_unless_fake(cls, v: Optional[str], info) -> Optional[str]:
        # We can only enforce this when use_fake_embeddings is available
        # Actual enforcement happens in get_kb_settings()
        return v

    def get_allowed_domains(self) -> List[str]:
        """Return the parsed list of explicitly allowed domains."""
        return [d.strip() for d in self.allowed_domains.split(",") if d.strip()]

    def is_domain_allowed(self, host: str) -> bool:
        """Check if a hostname is in the allow-list or ends with .gov.in."""
        host = host.lower()
        for d in self.get_allowed_domains():
            if host == d.lower():
                return True
        # Any .gov.in subdomain is allowed
        if host.endswith(".gov.in"):
            return True
        return False


@lru_cache(maxsize=1)
def get_kb_settings() -> KBSettings:
    """Load and validate KB settings.  Cached after first call."""
    s = KBSettings()  # type: ignore[call-arg]
    if not s.use_fake_embeddings and not s.embed_model:
        raise RuntimeError(
            "EMBED_MODEL is required when USE_FAKE_EMBEDDINGS is not true. "
            "Set EMBED_MODEL to a Gemini embedding model name, or set "
            "USE_FAKE_EMBEDDINGS=true for offline development."
        )
    if not s.use_fake_embeddings and not s.gemini_api_key:
        raise RuntimeError(
            "GEMINI_API_KEY is required when USE_FAKE_EMBEDDINGS is not true."
        )
    return s
