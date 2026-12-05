from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app.analyzer.evidence_formatter import format_evidence_pack
from app.analyzer.validator import validate_analysis_output
from app.appeal.schemas import GeneratedAppeal
from app.main import app
from app.orchestrator.service import AgentOrchestrator
from app.orchestrator.store import InvestigationStore
from app.reader.schemas import LetterResult, PolicyResult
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
