from __future__ import annotations

import json

import pytest

from app.analyzer.evidence_formatter import format_evidence_pack
from app.analyzer.validator import validate_analysis_output
from app.appeal.schemas import GeneratedAppeal
from app.orchestrator.service import (
    AgentOrchestrator,
    InvalidInvestigationStateError,
)
from app.orchestrator.store import InvestigationStore
from app.reader.schemas import LetterResult, PolicyResult
from tests.analyzer_fixtures import make_draft, make_evidence_pack


def _letter(**overrides) -> LetterResult:
    values = {
        "document_type": "rejection_letter",
        "language": "English",
        "insurer_name": "TEST insurer",
        "policy_number": "TEST-POLICY",
        "claim_number": "TEST-CLAIM",
        "rejection_category": "other",
        "rejection_reason_verbatim": "TEST RULE synthetic rejection reason",
    }
    values.update(overrides)
    return LetterResult.model_validate(values)


def _policy(**overrides) -> PolicyResult:
    values = {
        "insurer_name": "TEST insurer",
        "policy_number": "TEST-POLICY",
        "policy_start_date": "2023-01-01",
        "policy_end_date": "2024-12-31",
    }
    values.update(overrides)
    return PolicyResult.model_validate(values)


def _analysis(pack, *, outcome="LIKELY_SUPPORTED"):
    return validate_analysis_output(
        json.dumps(make_draft(pack, outcome=outcome)),
        pack,
        format_evidence_pack(pack),
    )


def _service(
    *,
    letter=None,
    policy=None,
    pack=None,
    analysis=None,
    retrieval=None,
    appeal=None,
):
    evidence_pack = pack or make_evidence_pack()
    return AgentOrchestrator(
        state_store=InvestigationStore(),
        letter_reader=letter or (lambda _data, _name: _letter()),
        policy_reader=policy or (lambda _data, _name: _policy()),
        evidence_retriever=retrieval or (lambda *_args, **_kwargs: evidence_pack),
        claim_analyzer=analysis or (lambda _pack: _analysis(_pack)),
        appeal_generator=appeal or (lambda *_args, **_kwargs: GeneratedAppeal(
            recipient="TEST grievance officer",
            subject="TEST request for review",
            appeal_body="TEST draft for review.",
            disclaimer="TEST draft only.",
            human_review_required=True,
            plain_text_letter="TEST editable draft.",
        )),
    )


def _start(service, *, letter=b"letter", policy=b"policy"):
    return service.investigate(letter, "letter.pdf", policy, "policy.pdf")


def test_complete_investigation_routes_through_existing_modules():
    calls = []
    pack = make_evidence_pack()
    service = _service(
        retrieval=lambda *_args, **_kwargs: (calls.append("retriever") or pack),
        analysis=lambda value: (calls.append("analyzer") or _analysis(value)),
    )

    result = _start(service)

    assert result.status == "completed"
    assert result.analysis is not None
    assert result.appeal is None
    assert calls == ["retriever", "analyzer"]
    assert [event.agent_name for event in result.events][-2:] == [
        "CLAIM_INVESTIGATOR",
        "ORCHESTRATOR",
    ]


def test_missing_policy_information_pauses_before_retrieval():
    calls = []
    service = _service(
        policy=lambda *_args: _policy(unreadable_or_missing=["policy_end_date"]),
        retrieval=lambda *_args, **_kwargs: calls.append("retrieval"),
    )

    result = _start(service)

    assert result.status == "awaiting_user_input"
    assert "Policy field: policy end date" in result.missing_information
    assert calls == []
    assert result.events[-1].status == "PAUSED"


def test_missing_renewal_or_portability_history_requests_user_input():
    service = _service(
        letter=lambda *_args: _letter(rejection_category="pre_existing_disease"),
        policy=lambda *_args: _policy(continuous_coverage_years=None),
    )

    result = _start(service)

    assert result.status == "awaiting_user_input"
    assert "Renewal/portability history (continuous coverage years)" in result.missing_information
    assert result.analysis is None


def test_insufficient_evidence_uses_one_focused_query_then_pauses():
    calls = []
    insufficient = make_evidence_pack(include_policy=False, include_regulatory=False)

    def retrieve(_letter, _policy, **kwargs):
        calls.append(kwargs.get("additional_queries"))
        return insufficient

    result = _start(_service(pack=insufficient, retrieval=retrieve))

    assert result.status == "awaiting_human_review"
    assert result.analysis is None
    assert len(calls) == 2
    assert calls[0] is None
    assert calls[1]
    assert any(event.decision == "Try one focused retrieval" for event in result.events)


def test_conflicting_policy_identifier_pauses_for_human_review():
    analyzer_calls = []
    service = _service(
        letter=lambda *_args: _letter(policy_number="TEST-LETTER-POLICY"),
        policy=lambda *_args: _policy(policy_number="TEST-DOCUMENT-POLICY"),
        analysis=lambda _pack: analyzer_calls.append(True),
    )

    result = _start(service)

    assert result.status == "awaiting_human_review"
    assert result.evidence_conflicts == ["Policy Number differs between the supplied documents."]
    assert analyzer_calls == []


def test_analyzer_reported_conflict_pauses_after_preliminary_analysis():
    pack = make_evidence_pack()
    service = _service(
        pack=pack,
        analysis=lambda value: _analysis(value, outcome="CONFLICTING_EVIDENCE"),
    )

    result = _start(service)

    assert result.status == "awaiting_human_review"
    assert result.analysis.assessment.outcome == "CONFLICTING_EVIDENCE"
    assert result.evidence_conflicts
    with pytest.raises(InvalidInvestigationStateError, match="Resolve evidence conflicts"):
        service.generate_appeal(result.investigation_id, user_requested=True)


def test_analyzer_failure_is_recorded_and_investigation_can_be_retried():
    service = _service(analysis=lambda _pack: (_ for _ in ()).throw(RuntimeError("failure")))

    result = _start(service)

    assert result.status == "failed"
    assert result.events[-1].agent_name == "CLAIM_INVESTIGATOR"
    assert result.events[-1].status == "FAILED"
    assert result.events[-1].metadata == {"error_type": "RuntimeError"}


def test_retrieval_failure_is_recorded_without_running_analyzer():
    analyzer_calls = []
    service = _service(
        retrieval=lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("failure")),
        analysis=lambda _pack: analyzer_calls.append(True),
    )

    result = _start(service)

    assert result.status == "failed"
    assert result.events[-1].agent_name == "POLICY_RESEARCH_AGENT"
    assert result.events[-1].status == "FAILED"
    assert analyzer_calls == []


def test_appeal_generation_requires_an_explicit_user_request():
    appeal_calls = []
    service = _service(appeal=lambda *_args, **_kwargs: appeal_calls.append(True))
    result = _start(service)

    with pytest.raises(InvalidInvestigationStateError, match="explicit user request"):
        service.generate_appeal(result.investigation_id, user_requested=False)

    assert appeal_calls == []
    assert result.appeal is None


def test_explicit_appeal_request_returns_review_required_draft():
    service = _service()
    result = _start(service)

    updated = service.generate_appeal(result.investigation_id, user_requested=True)

    assert updated.appeal is not None
    assert updated.appeal.human_review_required is True
    assert updated.appeal_status == "draft_ready"
    assert updated.events[-1].status == "WAITING_FOR_APPROVAL"
    assert "not been sent" in updated.next_action


def test_resume_after_updated_policy_supplies_missing_information():
    def read_policy(data, _name):
        if data == b"incomplete":
            return _policy(unreadable_or_missing=["policy_end_date"])
        return _policy()

    service = _service(policy=read_policy)
    paused = _start(service, policy=b"incomplete")
    assert paused.status == "awaiting_user_input"

    resumed = service.resume(
        paused.investigation_id,
        policy_bytes=b"updated",
        policy_filename="updated-policy.pdf",
    )

    assert resumed.status == "completed"
    assert resumed.policy.unreadable_or_missing == []
    assert resumed.analysis is not None
    assert any(event.action == "resume_investigation" for event in resumed.events)


def test_event_log_excludes_document_values_and_is_bounded():
    result = _start(_service())
    serialized_events = json.dumps([event.model_dump(mode="json") for event in result.events])

    assert "TEST-POLICY" not in serialized_events
    assert "TEST-CLAIM" not in serialized_events
    assert "synthetic rejection reason" not in serialized_events
    assert len(result.events) <= 100
