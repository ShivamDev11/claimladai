"""Retriever-specific settings, loaded only when retrieval is requested."""
from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class RetrieverSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    max_queries: int = Field(default=6, alias="RETRIEVER_MAX_QUERIES", ge=1)
    top_k: int = Field(default=5, alias="RETRIEVER_TOP_K", ge=1)
    max_evidence: int = Field(default=12, alias="RETRIEVER_MAX_EVIDENCE", ge=1)


@lru_cache(maxsize=1)
def get_retriever_settings() -> RetrieverSettings:
    return RetrieverSettings()
