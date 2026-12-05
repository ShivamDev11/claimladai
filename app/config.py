"""
app/config.py — Application settings loaded from environment / .env file.
Startup fails with a clear message if any required variable is missing.
"""
from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    gemini_api_key: str = Field(..., description="Google Gemini API key (required)")
    llm_model: str = Field(..., description="Gemini model name (required, e.g. gemini-1.5-flash)")
    use_fake_llm: bool = Field(default=False, description="When true, skip Gemini and return sample JSON")

    # Document processing limits
    max_file_size_bytes: int = 10 * 1024 * 1024  # 10 MB
    max_pages: int = 40
    policy_chunk_size: int = 5
    text_layer_min_chars: int = 50
    rasterise_dpi: int = 120
    frontend_origins: str = "http://localhost:5173"


def _load_settings() -> Settings:
    """Load and validate settings; raise a human-readable error on failure."""
    try:
        return Settings()  # type: ignore[call-arg]
    except Exception as exc:
        missing = []
        for line in str(exc).split("\n"):
            if "GEMINI_API_KEY" in line.upper():
                missing.append("GEMINI_API_KEY")
            if "LLM_MODEL" in line.upper():
                missing.append("LLM_MODEL")
        if missing:
            raise RuntimeError(
                f"Missing required environment variable(s): {', '.join(missing)}. "
                "Copy .env.example to .env and set the values."
            ) from exc
        raise


settings = _load_settings()
