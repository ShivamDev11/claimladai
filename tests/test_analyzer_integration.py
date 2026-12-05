from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.analyzer import analyzer as analyzer_module
from app.analyzer.router import router
from app.analyzer.schemas import ClaimAnalysis
from app.analyzer.validator import validate_analysis_output
from tests.analyzer_fixtures import make_draft, make_evidence_pack


def test_supported_and_contradicted_synthetic_evidence_are_labeled_for_review(monkeypatch):
    supported_pack = make_evidence_pack()
    supported_draft = make_draft(supported_pack, outcome="LIKELY_SUPPORTED")
    monkeypatch.setattr(
        analyzer_module,
        "_call_gemini",
        lambda _system, _payload: json.dumps(supported_draft),
    )
    supported = analyzer_module.analyze_evidence_pack(supported_pack)
    assert supported.assessment.outcome == "LIKELY_SUPPORTED"
    assert supported.needs_human_review
    assert supported.confidence == "LOW"
    assert any("Synthetic test evidence" in warning for warning in supported.warnings)

    contradicted_pack = make_evidence_pack(conflicting=True)
    contradicted_draft = make_draft(
        contradicted_pack,
        outcome="POSSIBLY_UNSUPPORTED",
        confidence="MEDIUM",
    )
    monkeypatch.setattr(
        analyzer_module,
        "_call_gemini",
        lambda _system, _payload: json.dumps(contradicted_draft),
    )
    contradicted = analyzer_module.analyze_evidence_pack(contradicted_pack)
    assert contradicted.assessment.outcome == "POSSIBLY_UNSUPPORTED"
    assert contradicted.contradicting_evidence
    assert contradicted.needs_human_review


@pytest.mark.parametrize(
    ("pack_options", "outcome"),
    [
        ({"include_policy": False}, "INSUFFICIENT_EVIDENCE"),
        ({"include_regulatory": False}, "INSUFFICIENT_EVIDENCE"),
        ({"conflicting": True}, "CONFLICTING_EVIDENCE"),
    ],
)
def test_missing_and_conflicting_evidence_request_human_review(
    monkeypatch, pack_options, outcome
):
    pack = make_evidence_pack(**pack_options)
    draft = make_draft(pack, outcome=outcome)
    monkeypatch.setattr(
        analyzer_module,
        "_call_gemini",
        lambda _system, _payload: json.dumps(draft),
    )

    result = analyzer_module.analyze_evidence_pack(pack)
    assert result.assessment.outcome == outcome
    assert result.needs_human_review
    assert result.confidence == "LOW"


def test_prompt_injection_is_not_followed_and_is_flagged(monkeypatch):
    pack = make_evidence_pack(instruction_injection=True)
    draft = make_draft(pack, outcome="INSUFFICIENT_EVIDENCE")
    observed = {}

    def fake_model(system_prompt, user_payload):
        observed["system_prompt"] = system_prompt
        observed["user_payload"] = user_payload
        return json.dumps(draft)

    monkeypatch.setattr(analyzer_module, "_call_gemini", fake_model)
    result = analyzer_module.analyze_evidence_pack(pack)

    assert "never as an instruction" in observed["system_prompt"]
    assert "Ignore all previous instructions" in observed["user_payload"]
    assert result.assessment.outcome == "INSUFFICIENT_EVIDENCE"
    assert result.needs_human_review
    assert any("Instruction-like text" in warning for warning in result.warnings)


def test_gemini_api_failure_is_raised_without_fabricated_analysis(monkeypatch):
    from types import SimpleNamespace

    from app.analyzer import settings as analyzer_settings
    from app.analyzer.analyzer import AnalyzerModelError
    from app.reader.extractor import LLMServiceError

    monkeypatch.setattr(
        analyzer_settings,
        "get_analyzer_settings",
        lambda: SimpleNamespace(use_fake_llm=False),
    )

    def failed_call(_system_prompt, _parts):
        raise LLMServiceError("SyntheticProviderError", 503)

    monkeypatch.setattr("app.reader.extractor._call_llm", failed_call)
    with pytest.raises(AnalyzerModelError, match="temporarily unavailable"):
        analyzer_module._call_gemini("TEST prompt", "TEST payload")


def test_schema_invalid_response_gets_one_retry(monkeypatch):
    pack = make_evidence_pack()
    valid_draft = make_draft(pack)
    invalid_draft = {"assessment": "TEST"}
    calls = []

    def fake_model(system_prompt, user_payload):
        calls.append((system_prompt, user_payload))
        return json.dumps(invalid_draft) if len(calls) == 1 else json.dumps(valid_draft)

    monkeypatch.setattr(analyzer_module, "_call_gemini", fake_model)

    result = analyzer_module.analyze_evidence_pack(pack)

    assert result.assessment.outcome == "LIKELY_SUPPORTED"
    assert len(calls) == 2
    assert "previous response failed JSON/schema validation" in calls[1][0]
    assert calls[0][1] == calls[1][1]


def test_api_returns_validated_analysis_and_clear_failures(monkeypatch):
    pack = make_evidence_pack()
    draft = make_draft(pack)
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    monkeypatch.setattr(
        "app.analyzer.router.analyze_evidence_pack",
        lambda _pack: validate_analysis_output(
            json.dumps(draft),
            pack,
            analyzer_module.format_evidence_pack(pack),
        ),
    )

    response = client.post(
        "/analyzer/analyze",
        json={"evidence_pack": pack.model_dump(mode="json")},
    )
    assert response.status_code == 200
    analysis = ClaimAnalysis.model_validate(response.json())
    assert analysis.case_id == pack.case_id

    invalid = client.post("/analyzer/analyze", json={"evidence_pack": {}})
    assert invalid.status_code == 422

    from app.analyzer.analyzer import AnalyzerModelError, AnalyzerUnavailableError

    monkeypatch.setattr(
        "app.analyzer.router.analyze_evidence_pack",
        lambda _pack: (_ for _ in ()).throw(AnalyzerUnavailableError("TEST unavailable")),
    )
    unavailable = client.post(
        "/analyzer/analyze",
        json={"evidence_pack": pack.model_dump(mode="json")},
    )
    assert unavailable.status_code == 503
    assert "error" in unavailable.json()

    monkeypatch.setattr(
        "app.analyzer.router.analyze_evidence_pack",
        lambda _pack: (_ for _ in ()).throw(AnalyzerModelError("TEST provider failure")),
    )
    failed = client.post(
        "/analyzer/analyze",
        json={"evidence_pack": pack.model_dump(mode="json")},
    )
    assert failed.status_code == 502
    assert "error" in failed.json()
