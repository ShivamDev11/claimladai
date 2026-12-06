from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app.analyzer.evidence_formatter import format_evidence_pack
from app.analyzer.validator import validate_analysis_output
from app.appeal.schemas import GeneratedAppeal
from app.main import app
from app.orchestrator.service import AgentOrchestrator
from app.orchestrator.store import InvestigationStore
from app.reader.schemas import ErrorResult, HistoricalAwardResult, LetterResult, PolicyResult
from tests.analyzer_fixtures import make_draft, make_evidence_pack


def _letter(*_args):
    return LetterResult(
        document_type="rejection_letter",
        language="English",
        insurer_name="TEST insurer",
        policy_number="TEST-POLICY",
        claim_number="TEST-CLAIM",
        rejection_category="other",
        rejection_reason_verbatim="TEST RULE synthetic reason",
    )


def _policy(*_args):
    return PolicyResult(
        insurer_name="TEST insurer",
        policy_number="TEST-POLICY",
        policy_start_date="2023-01-01",
        policy_end_date="2024-12-31",
    )


def test_orchestrator_routes_are_registered_and_preserve_legacy_module_apis(monkeypatch):
    evidence_pack = make_evidence_pack()
    analysis = validate_analysis_output(
        json.dumps(make_draft(evidence_pack)),
        evidence_pack,
        format_evidence_pack(evidence_pack),
    )
    service = AgentOrchestrator(
        state_store=InvestigationStore(),
        letter_reader=_letter,
        policy_reader=_policy,
        evidence_retriever=lambda *_args, **_kwargs: evidence_pack,
        claim_analyzer=lambda _pack: analysis,
        appeal_generator=lambda *_args, **_kwargs: GeneratedAppeal(
            recipient="TEST officer",
            subject="TEST review request",
            appeal_body="TEST draft.",
            disclaimer="TEST draft only.",
            human_review_required=True,
            plain_text_letter="TEST editable draft.",
        ),
    )
    monkeypatch.setattr("app.orchestrator.router.orchestrator", service)
    client = TestClient(app)

    start = client.post(
        "/orchestrator/investigate",
        files={
            "letter_file": ("letter.pdf", b"%PDF-1.4 synthetic letter", "application/pdf"),
            "policy_file": ("policy.pdf", b"%PDF-1.4 synthetic policy", "application/pdf"),
        },
    )
    assert start.status_code == 200
    data = start.json()
    investigation_id = data["investigation_id"]
    assert data["status"] == "completed"
    assert data["events"][0]["event_id"]
    assert data["appeal"] is None

    status = client.get(f"/orchestrator/investigations/{investigation_id}")
    events = client.get(f"/orchestrator/investigations/{investigation_id}/events")
    assert status.status_code == 200
    assert events.status_code == 200
    assert events.json()["events"] == data["events"]

    draft = client.post(
        f"/orchestrator/investigations/{investigation_id}/generate-appeal",
    )
    assert draft.status_code == 200
    assert draft.json()["appeal"]["human_review_required"] is True
    assert draft.json()["events"][-1]["status"] == "WAITING_FOR_APPROVAL"

    legacy_health = client.get("/health")
    assert legacy_health.status_code == 200


def test_reader_rejects_unsupported_case_document_with_422(monkeypatch):
    monkeypatch.setattr(
        "app.main.extract_case_document",
        lambda *_args: ErrorResult(
            error=(
                "Unsupported document type. Upload an insurer-issued health "
                "insurance claim rejection or repudiation letter."
            ),
            needs_user_action=True,
        ),
    )

    response = TestClient(app).post(
        "/reader/case-document",
        files={"file": ("award.pdf", b"%PDF-1.4 synthetic award", "application/pdf")},
    )

    assert response.status_code == 422
    assert response.json()["detail"]["error"].startswith("Unsupported document type.")


def test_reader_returns_historical_award_schema_for_content_classified_award(monkeypatch):
    award = HistoricalAwardResult(
        document_type="INSURANCE_OMBUDSMAN_AWARD",
        case_reference_number="SYN-REF-01",
        final_decision="Synthetic decision",
    )
    monkeypatch.setattr("app.main.extract_case_document", lambda *_args: award)

    response = TestClient(app).post(
        "/reader/case-document",
        files={"file": ("unrelated-name.png", b"\x89PNG\r\n\x1a\nsynthetic", "image/png")},
    )

    assert response.status_code == 200
    assert response.json()["document_type"] == "INSURANCE_OMBUDSMAN_AWARD"
    assert response.json()["case_reference_number"] == "SYN-REF-01"


def test_orchestrator_returns_historical_award_without_claim_or_policy_fields(monkeypatch):
    award = HistoricalAwardResult(
        document_type="INSURANCE_OMBUDSMAN_AWARD",
        ombudsman_centre="Synthetic centre",
        case_reference_number="SYN-REF-02",
        final_decision="Synthetic decision",
    )
    service = AgentOrchestrator(
        state_store=InvestigationStore(),
        letter_reader=lambda *_args: award,
    )
    monkeypatch.setattr("app.orchestrator.router.orchestrator", service)

    response = TestClient(app).post(
        "/orchestrator/investigate",
        files={"letter_file": ("award.png", b"\x89PNG\r\n\x1a\nsynthetic", "image/png")},
    )

    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "completed"
    assert result["historical_award"]["case_reference_number"] == "SYN-REF-02"
    assert result["letter"] is None
    assert result["policy"] is None
    assert result["missing_information"] == []


def test_orchestrator_rejects_unsupported_case_document_with_422(monkeypatch):
    service = AgentOrchestrator(
        state_store=InvestigationStore(),
        letter_reader=lambda *_args: ErrorResult(
            error=(
                "Unsupported document type. Upload an insurer-issued health "
                "insurance claim rejection or repudiation letter."
            ),
            needs_user_action=True,
        ),
    )
    monkeypatch.setattr("app.orchestrator.router.orchestrator", service)

    response = TestClient(app).post(
        "/orchestrator/investigate",
        files={"letter_file": ("award.pdf", b"%PDF-1.4 synthetic award", "application/pdf")},
    )

    assert response.status_code == 422
    assert response.json()["detail"].startswith("Unsupported document type.")
