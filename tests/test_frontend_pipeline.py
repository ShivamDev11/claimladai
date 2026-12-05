from __future__ import annotations

import json
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.analyzer.evidence_formatter import format_evidence_pack
from app.analyzer.validator import validate_analysis_output
from app.appeal.schemas import GeneratedAppeal
from app.main import app
from app.reader.schemas import LetterResult, PolicyResult
from tests.analyzer_fixtures import make_draft, make_evidence_pack


def test_existing_api_contracts_support_frontend_investigation_flow(monkeypatch):
    letter = LetterResult.model_validate({
        "document_type": "rejection_letter",
        "language": "en",
        "insurer_name": "TEST insurer",
        "policy_number": "TEST-POLICY",
        "claim_number": "TEST-CLAIM",
        "rejection_category": "other",
        "rejection_reason_verbatim": "TEST RULE synthetic rejection reason",
    })
    policy = PolicyResult.model_validate({
        "insurer_name": "TEST insurer",
        "policy_number": "TEST-POLICY",
    })
    evidence_pack = make_evidence_pack()
    analysis_draft = make_draft(evidence_pack)
    analysis = validate_analysis_output(
        json.dumps(analysis_draft),
        evidence_pack,
        format_evidence_pack(evidence_pack),
    )
    appeal = GeneratedAppeal(
        recipient="Test grievance officer",
        subject="Request for review",
        appeal_body="Review the supplied records.",
        supporting_documents=[],
        missing_information=["Policyholder contact details"],
        disclaimer="Draft only.",
        human_review_required=True,
        plain_text_letter="DRAFT: Review before sending.",
    )

    monkeypatch.setattr("app.main.extract_letter", lambda _bytes, _name: letter)
    monkeypatch.setattr("app.main.extract_policy", lambda _bytes, _name: policy)
    monkeypatch.setattr(
        "app.retriever.router._get_kb",
        lambda: SimpleNamespace(is_ready=lambda: True),
    )
    monkeypatch.setattr(
        "app.retriever.router.build_evidence_pack",
        lambda _letter, _policy, **_kwargs: evidence_pack,
    )
    monkeypatch.setattr(
        "app.analyzer.router.analyze_evidence_pack",
        lambda _pack: analysis,
    )
    monkeypatch.setattr(
        "app.appeal.router.generate_appeal",
        lambda *_args, **_kwargs: appeal,
    )

    client = TestClient(app)
    letter_response = client.post(
        "/reader/letter",
        files={"file": ("rejection.pdf", b"%PDF-1.4 synthetic", "application/pdf")},
    )
    policy_response = client.post(
        "/reader/policy",
        files={"file": ("policy.pdf", b"%PDF-1.4 synthetic", "application/pdf")},
    )
    assert letter_response.status_code == 200
    assert policy_response.status_code == 200

    evidence_response = client.post(
        "/retriever/evidence",
        json={
            "letter": letter_response.json(),
            "policy": policy_response.json(),
            "keyword_only": False,
        },
    )
    assert evidence_response.status_code == 200

    analysis_response = client.post(
        "/analyzer/analyze",
        json={"evidence_pack": evidence_response.json()},
    )
    assert analysis_response.status_code == 200

    appeal_response = client.post(
        "/appeal/generate",
        json={
            "evidence_pack": evidence_response.json(),
            "analysis": analysis_response.json(),
            "letter": letter_response.json(),
            "policy": policy_response.json(),
        },
    )
    assert appeal_response.status_code == 200
    assert appeal_response.json()["plain_text_letter"] == appeal.plain_text_letter
