"""Run Gemini analysis over a Module 3 EvidencePack."""
from __future__ import annotations

import json

from app.analyzer.evidence_formatter import format_evidence_pack
from app.analyzer.prompts import ANALYZER_SYSTEM_PROMPT
from app.analyzer.schemas import ClaimAnalysis, ClaimAnalysisDraft
from app.analyzer.validator import (
    AnalysisOutputError,
    RetryableAnalysisOutputError,
    validate_analysis_output,
)
from app.retriever.schemas import EvidencePack


class AnalyzerUnavailableError(RuntimeError):
    """Raised when the configured analyzer cannot be used."""


class AnalyzerModelError(RuntimeError):
    """Raised when the configured model provider fails."""


def _call_gemini(system_prompt: str, user_payload: str) -> str:
    from app.analyzer.settings import get_analyzer_settings
    from app.reader.extractor import LLMServiceError, _call_llm

    settings = get_analyzer_settings()
    if settings.use_fake_llm:
        raise AnalyzerUnavailableError(
            "Claim analyzer is unavailable in USE_FAKE_LLM mode; configure Gemini to analyze evidence."
        )
    try:
        return _call_llm(system_prompt, [user_payload])
    except LLMServiceError as exc:
        raise AnalyzerModelError(str(exc)) from exc


def analyze_evidence_pack(evidence_pack: EvidencePack) -> ClaimAnalysis:
    formatted = format_evidence_pack(evidence_pack)
    schema = ClaimAnalysisDraft.model_json_schema()
    system_prompt = (
        ANALYZER_SYSTEM_PROMPT
        + "\n\nJSON schema for the required response:\n"
        + json.dumps(schema, ensure_ascii=False)
    )
    raw_output = _call_gemini(system_prompt, formatted.prompt_payload)
    try:
        return validate_analysis_output(raw_output, evidence_pack, formatted)
    except RetryableAnalysisOutputError as first_error:
        retry_prompt = (
            system_prompt
            + "\n\nYour previous response failed JSON/schema validation. "
            "Return a corrected JSON object only. Do not change the evidence-based "
            "assessment or infer missing facts. Validation issues: "
            + str(first_error)
        )
        retry_output = _call_gemini(retry_prompt, formatted.prompt_payload)
        try:
            return validate_analysis_output(retry_output, evidence_pack, formatted)
        except RetryableAnalysisOutputError as retry_error:
            raise RetryableAnalysisOutputError(
                f"Gemini response remained invalid after one retry: {retry_error}"
            ) from retry_error


__all__ = [
    "AnalysisOutputError",
    "AnalyzerModelError",
    "AnalyzerUnavailableError",
    "analyze_evidence_pack",
]
