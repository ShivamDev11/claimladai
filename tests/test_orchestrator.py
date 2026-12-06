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
from app.reader.schemas import ErrorResult, HistoricalAwardResult, LetterResult, PolicyResult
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


def _award(**overrides) -> HistoricalAwardResult:
    values = {
        "document_type": "INSURANCE_OMBUDSMAN_AWARD",
        "case_reference_number": "SYN-REF-01",
        "complainant": "Synthetic complainant",
        "insurer_name": "Synthetic insurer",
        "policy_type": "Health insurance",
        "treatment_date": "2010-03-01",
        "award_date": "2011-06-01",
        "award_quoted_clause": "Synthetic clause quoted in award",
        "final_decision": "Synthetic decision",
    }
    values.update(overrides)
    return HistoricalAwardResult.model_validate(values)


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


def test_historical_award_skips_standard_claim_requirements_and_analysis():
    retrieval_calls = []
    analysis_calls = []
    service = _service(
        letter=lambda *_args: _award(),
        retrieval=lambda *_args, **_kwargs: retrieval_calls.append(True),
        analysis=lambda *_args: analysis_calls.append(True),
    )

    result = _start(service, policy=None)

    assert result.status == "completed"
    assert result.historical_award.case_reference_number == "SYN-REF-01"
    assert result.letter is None
    assert result.policy is None
    assert result.evidence_pack is None
    assert result.analysis is None
    assert result.missing_information == []
    assert result.policy_compatibility == "unverified"
    assert "No policy wording was supplied" in result.policy_compatibility_warning
    assert retrieval_calls == []
    assert analysis_calls == []


def test_historical_award_activity_labels_are_content_aware():
    service = _service(letter=lambda *_args: _award())

    result = _start(service, policy=None)

    read_events = [event for event in result.events if event.action == "read_rejection_letter"]
    assert [event.decision for event in read_events] == [
        "Read historical Ombudsman award",
        "Read historical Ombudsman award",
    ]
    assert all(event.metadata["document_type"] == "INSURANCE_OMBUDSMAN_AWARD" for event in read_events)


def test_standard_rejection_letter_activity_labels_are_content_aware():
    service = _service(letter=lambda *_args: _letter())

    result = _start(service, policy=None)

    read_events = [event for event in result.events if event.action == "read_rejection_letter"]
    assert [event.decision for event in read_events] == [
        "Read insurer rejection letter",
        "Read insurer rejection letter",
    ]
    assert all(event.metadata["document_type"] == "rejection_letter" for event in read_events)


def test_policy_document_activity_labels_are_content_aware():
    service = _service(policy=lambda *_args: _policy())

    result = _start(service)

    read_events = [event for event in result.events if event.action == "extract_policy"]
    assert [event.decision for event in read_events] == [
        "Read health insurance policy",
        "Read health insurance policy",
    ]
    assert all(event.metadata["document_type"] == "HEALTH_INSURANCE_POLICY" for event in read_events)


def test_historical_policy_is_verified_only_with_matching_version_and_validity_dates():
    service = _service(
        letter=lambda *_args: _award(
            policy_uin_mentioned="TEST-UIN",
            policy_version_mentioned="Version 1",
        ),
        policy=lambda *_args: _policy(
            uin="TEST-UIN",
            version_label="Version 1",
            version_effective_date="2009-01-01",
            version_end_date="2012-12-31",
        ),
    )

    result = _start(service)

    assert result.status == "completed"
    assert result.policy_compatibility == "verified_match"
    assert result.policy_compatibility_warning is None


def test_historical_policy_mismatch_is_not_presented_as_applicable():
    service = _service(
        letter=lambda *_args: _award(policy_uin_mentioned="OLD-UIN"),
        policy=lambda *_args: _policy(
            uin="NEW-UIN",
            version_effective_date="2009-01-01",
            version_end_date="2012-12-31",
        ),
    )

    result = _start(service)

    assert result.status == "completed"
    assert result.policy_compatibility == "mismatch"
    assert "not verified as applicable" in result.policy_compatibility_warning


def test_historical_policy_remains_unverified_if_an_award_identifier_is_missing():
    service = _service(
        letter=lambda *_args: _award(
            policy_uin_mentioned="TEST-UIN",
            policy_version_mentioned="Version 1",
        ),
        policy=lambda *_args: _policy(
            version_label="Version 1",
            version_effective_date="2009-01-01",
            version_end_date="2012-12-31",
        ),
    )

    result = _start(service)

    assert result.policy_compatibility == "unverified"
    assert "does not expose every UIN or version identifier" in result.policy_compatibility_warning


def test_historical_policy_remains_unverified_when_treatment_date_is_missing():
    service = _service(
        letter=lambda *_args: _award(
            treatment_date=None,
            award_date="2011-06-01",
            policy_uin_mentioned="TEST-UIN",
            policy_version_mentioned="Version 1",
        ),
        policy=lambda *_args: _policy(
            uin="TEST-UIN",
            version_label="Version 1",
            version_effective_date="2009-01-01",
            version_end_date="2012-12-31",
        ),
    )

    result = _start(service)

    assert result.historical_award.treatment_date is None
    assert result.historical_award.award_date == "2011-06-01"
    assert result.policy_compatibility == "unverified"
    assert "do not provide a complete treatment date" in result.policy_compatibility_warning.casefold()


def test_standard_rejection_can_continue_without_optional_uploaded_policy():
    result = _start(_service(), policy=None)

    assert result.status == "completed"
    assert result.letter is not None
    assert result.policy is None
    assert result.evidence_pack is not None
    assert result.analysis is not None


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


def test_generic_policy_wording_does_not_require_an_individual_policy_number():
    service = _service(
        policy=lambda *_args: _policy(
            policy_number=None,
            missing_fields=[{
                "field": "policy_number",
                "reason": "required_for_workflow",
            }],
        ),
    )

    result = _start(service)

    assert result.status == "completed"
    assert result.missing_information == []


def test_structured_required_fields_pause_but_source_absence_does_not():
    required_result = _start(_service(
        letter=lambda *_args: _letter(missing_fields=[{
            "field": "claimed_amount",
            "reason": "required_for_workflow",
        }]),
    ))
    absent_result = _start(_service(
        letter=lambda *_args: _letter(missing_fields=[{
            "field": "claimed_amount",
            "reason": "not_in_source",
        }]),
    ))

    assert required_result.status == "awaiting_user_input"
    assert "Letter field: claimed amount" in required_result.missing_information
    assert absent_result.status == "completed"
    assert absent_result.missing_information == []


def test_unsupported_case_document_fails_before_evidence_retrieval():
    retrieval_calls = []
    service = _service(
        letter=lambda *_args: ErrorResult(
            error=(
                "Unsupported document type. Upload an insurer-issued health "
                "insurance claim rejection or repudiation letter."
            ),
            needs_user_action=True,
        ),
        retrieval=lambda *_args, **_kwargs: retrieval_calls.append(True),
    )

    result = _start(service)

    assert result.status == "failed"
    assert result.next_action.startswith("Unsupported document type.")
    assert result.evidence_pack is None
    assert retrieval_calls == []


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
