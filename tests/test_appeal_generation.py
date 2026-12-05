from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.analyzer.evidence_formatter import format_evidence_pack
from app.analyzer.schemas import MissingInformation
from app.analyzer.validator import validate_analysis_output
from app.appeal import appeal as appeal_module
from app.appeal.router import router
from app.appeal.schemas import GeneratedAppeal
from app.reader.extractor import LLMServiceError
from tests.analyzer_fixtures import make_draft, make_evidence_pack


def _make_analysis(pack, outcome: str = "POSSIBLY_UNSUPPORTED"):
    draft = make_draft(
        pack,
        outcome=outcome,
        confidence="MEDIUM",
        include_missing_information=True,
    )
    return validate_analysis_output(
        json.dumps(draft),
        pack,
        format_evidence_pack(pack),
    )


def _model_response(analysis, *, text: str | None = None, evidence_ids=None):
    ids = evidence_ids or analysis.assessment.evidence_ids[:1]
    return json.dumps({
        "response_points": [{
            "text": text or (
                "Please review the records describing the coverage history and "
                "reconcile them with the reason communicated."
            ),
            "evidence_ids": ids,
        }]
    })


def test_generates_evidence_based_copyable_draft(monkeypatch):
    pack = make_evidence_pack()
    analysis = _make_analysis(pack)
    monkeypatch.setattr(
        appeal_module,
        "_call_gemini",
        lambda _system, _payload: _model_response(analysis),
    )

    appeal = appeal_module.generate_appeal(pack, analysis)

    assert appeal.human_review_required is True
    assert appeal.recipient == "Grievance Redressal Officer, TEST insurer"
    assert "TEST-CLAIM" in appeal.subject
    assert "Clause 4.2" in appeal.appeal_body
    assert "TEST RULE synthetic IRDAI source" in appeal.appeal_body
    assert "DRAFT" in appeal.plain_text_letter
    assert "[Policyholder name]" in appeal.plain_text_letter
    assert "does not guarantee" in appeal.disclaimer
    assert appeal.appeal_body.count("reconsider") >= 1
    assert "detailed written explanation" in appeal.appeal_body


def test_unverified_coverage_history_is_called_out(monkeypatch):
    pack = make_evidence_pack()
    analysis = _make_analysis(pack)
    analysis = analysis.model_copy(update={
        "missing_information": [MissingInformation(
            information="Continuity and portability history are missing.",
            why_it_could_change_assessment="A coverage gap could affect the calculation.",
            evidence_ids=analysis.assessment.evidence_ids[:1],
        )]
    })
    monkeypatch.setattr(
        appeal_module,
        "_call_gemini",
        lambda _system, _payload: _model_response(analysis),
    )

    appeal = appeal_module.generate_appeal(pack, analysis)

    assert "continuity is not verified" in appeal.appeal_body
    assert "PREPARATION CHECKLIST — remove this section before sending" in appeal.plain_text_letter


def test_missing_policyholder_details_are_explicit_placeholders(monkeypatch):
    pack = make_evidence_pack()
    analysis = _make_analysis(pack)
    monkeypatch.setattr(
        appeal_module,
        "_call_gemini",
        lambda _system, _payload: _model_response(analysis),
    )

    appeal = appeal_module.generate_appeal(pack, analysis)

    assert any("Policyholder name" in item for item in appeal.missing_information)
    assert "[Policyholder name]" in appeal.plain_text_letter
    assert "[Postal address]" in appeal.plain_text_letter


def test_missing_regulatory_evidence_produces_no_regulatory_citations(monkeypatch):
    pack = make_evidence_pack(include_regulatory=False)
    analysis = _make_analysis(pack, "INSUFFICIENT_EVIDENCE")
    monkeypatch.setattr(
        appeal_module,
        "_call_gemini",
        lambda _system, _payload: _model_response(analysis),
    )

    appeal = appeal_module.generate_appeal(pack, analysis)

    assert "Retrieved regulatory material" not in appeal.appeal_body
    assert "IRDAI" not in appeal.plain_text_letter
    assert "Ombudsman" not in appeal.plain_text_letter


@pytest.mark.parametrize(
    ("outcome", "expected_phrase"),
    [
        ("POSSIBLY_UNSUPPORTED", "may warrant re-examination"),
        ("INSUFFICIENT_EVIDENCE", "insufficient to determine"),
        ("CONFLICTING_EVIDENCE", "conflicting information"),
    ],
)
def test_assessment_uncertainty_is_preserved(
    monkeypatch, outcome: str, expected_phrase: str
):
    pack = make_evidence_pack(conflicting=outcome == "CONFLICTING_EVIDENCE")
    analysis = _make_analysis(pack, outcome)
    monkeypatch.setattr(
        appeal_module,
        "_call_gemini",
        lambda _system, _payload: _model_response(analysis),
    )

    appeal = appeal_module.generate_appeal(pack, analysis)

    assert expected_phrase in appeal.appeal_body
    assert appeal.human_review_required is True
    assert "guaranteed to win" not in appeal.appeal_body
    assert "will definitely win" not in appeal.appeal_body


def test_malformed_gemini_output_is_retried_then_reported(monkeypatch):
    pack = make_evidence_pack()
    analysis = _make_analysis(pack)
    calls = []

    def malformed(_system, _payload):
        calls.append(True)
        return "not JSON"

    monkeypatch.setattr(appeal_module, "_call_gemini", malformed)

    with pytest.raises(
        appeal_module.RetryableAppealOutputError,
        match="remained invalid after one retry",
    ):
        appeal_module.generate_appeal(pack, analysis)
    assert len(calls) == 2


def test_gemini_provider_failure_is_reported(monkeypatch):
    monkeypatch.setattr(
        "app.analyzer.settings.get_analyzer_settings",
        lambda: SimpleNamespace(use_fake_llm=False),
    )

    def fail(_system, _parts):
        raise LLMServiceError("SyntheticProviderError", 503)

    monkeypatch.setattr("app.reader.extractor._call_llm", fail)

    with pytest.raises(appeal_module.AppealModelError):
        appeal_module._call_gemini("TEST prompt", "TEST payload")


@pytest.mark.parametrize(
    ("text", "ids", "message"),
    [
        (
            "Clause 99.1 proves the rejection was unlawful.",
            None,
            "policy or legal citation",
        ),
        (
            "The supplied records support the request.",
            ["INVENTED-999"],
            "not present in ClaimAnalysis",
        ),
        (
            "John Smith's records support the request.",
            None,
            "name not present",
        ),
        (
            "The policyholder paid Rs. 99,999.",
            None,
            "number not present",
        ),
    ],
)
def test_unverified_citations_and_policy_clauses_are_rejected(
    monkeypatch, text: str, ids, message: str
):
    pack = make_evidence_pack()
    analysis = _make_analysis(pack)
    monkeypatch.setattr(
        appeal_module,
        "_call_gemini",
        lambda _system, _payload: _model_response(
            analysis, text=text, evidence_ids=ids
        ),
    )

    with pytest.raises(
        appeal_module.RetryableAppealOutputError,
        match=message,
    ):
        appeal_module.generate_appeal(pack, analysis)


def test_api_accepts_validated_inputs_and_returns_copyable_letter(monkeypatch):
    pack = make_evidence_pack()
    analysis = _make_analysis(pack)
    monkeypatch.setattr(
        "app.appeal.router.generate_appeal",
        lambda _pack, _analysis, **_kwargs: GeneratedAppeal(
            recipient="Grievance Redressal Officer, TEST insurer",
            subject="Request for review",
            appeal_body="TEST appeal body",
            supporting_documents=[],
            missing_information=[],
            disclaimer="TEST draft disclaimer",
            human_review_required=True,
            plain_text_letter="TEST copyable letter",
        ),
    )
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)

    response = client.post(
        "/appeal/generate",
        json={
            "evidence_pack": pack.model_dump(mode="json"),
            "analysis": analysis.model_dump(mode="json"),
        },
    )

    assert response.status_code == 200
    assert response.json()["plain_text_letter"] == "TEST copyable letter"
    invalid = client.post("/appeal/generate", json={"evidence_pack": {}})
    assert invalid.status_code == 422
