from __future__ import annotations

import json

import pytest

from app.analyzer.evidence_formatter import format_evidence_pack
from app.analyzer.validator import (
    AnalysisOutputError,
    RetryableAnalysisOutputError,
    validate_analysis_output,
)
from tests.analyzer_fixtures import make_draft, make_evidence_pack


def test_valid_output_resolves_only_pack_citations():
    pack = make_evidence_pack()
    formatted = format_evidence_pack(pack)
    draft = make_draft(pack)

    result = validate_analysis_output(json.dumps(draft), pack, formatted)

    assert result.case_id == pack.case_id
    assert result.analysis_status == "completed"
    assert result.supporting_evidence[0].excerpt in {
        citation.excerpt for citation in formatted.citations.values()
    }
    assert result.supporting_evidence[0].evidence_id in formatted.citations
    assert result.confidence == "LOW"
    assert result.needs_human_review
    assert any("Synthetic test evidence" in warning for warning in result.warnings)


def test_overlapping_evidence_id_is_resolved_as_uncertain_without_losing_other_conflicts():
    pack = make_evidence_pack()
    formatted = format_evidence_pack(pack)
    draft = make_draft(pack, outcome="CONFLICTING_EVIDENCE")
    fact_id = next(
        evidence_id
        for evidence_id, citation in formatted.citations.items()
        if citation.evidence_type == "computed_fact"
    )
    policy_id = next(
        evidence_id
        for evidence_id, citation in formatted.citations.items()
        if citation.evidence_type == "policy"
    )
    regulatory_id = next(
        evidence_id
        for evidence_id, citation in formatted.citations.items()
        if citation.evidence_type in ("irdai", "ombudsman", "regulatory")
    )
    draft["supporting_evidence_ids"] = [fact_id, policy_id, fact_id]
    draft["contradicting_evidence_ids"] = [fact_id, regulatory_id]

    result = validate_analysis_output(json.dumps(draft), pack, formatted)
    supporting_ids = {item.evidence_id for item in result.supporting_evidence}
    contradicting_ids = {item.evidence_id for item in result.contradicting_evidence}
    uncertain_ids = {item.evidence_id for item in result.uncertain_evidence}

    assert fact_id in uncertain_ids
    assert fact_id not in supporting_ids | contradicting_ids
    assert policy_id in supporting_ids
    assert regulatory_id in contradicting_ids
    assert not (supporting_ids & contradicting_ids)
    assert not (supporting_ids & uncertain_ids)
    assert not (contradicting_ids & uncertain_ids)
    assert result.uncertain_evidence[0].excerpt == formatted.citations[fact_id].excerpt


def test_distinct_contradictory_evidence_stays_contradicting():
    pack = make_evidence_pack()
    formatted = format_evidence_pack(pack)
    draft = make_draft(pack, outcome="CONFLICTING_EVIDENCE")

    result = validate_analysis_output(json.dumps(draft), pack, formatted)

    assert result.contradicting_evidence
    assert result.contradicting_evidence[0].evidence_id in formatted.citations
    assert not (
        {item.evidence_id for item in result.supporting_evidence}
        & {item.evidence_id for item in result.contradicting_evidence}
    )


def test_debug_validation_never_logs_model_content(caplog):
    import logging

    pack = make_evidence_pack()
    formatted = format_evidence_pack(pack)
    private_marker = "SYNTHETIC_PRIVATE_DOCUMENT_SENTINEL"
    draft = make_draft(pack)
    draft["executive_summary"]["text"] = private_marker
    draft.pop("timeline_analysis")

    with caplog.at_level(logging.DEBUG, logger="app.analyzer.validator"):
        with pytest.raises(RetryableAnalysisOutputError):
            validate_analysis_output(json.dumps(draft), pack, formatted)

    assert private_marker not in caplog.text
    assert "response content omitted" in caplog.text


def test_valid_json_inside_markdown_fence_is_accepted():
    pack = make_evidence_pack()
    formatted = format_evidence_pack(pack)
    draft = make_draft(pack)

    result = validate_analysis_output(
        "```json\n" + json.dumps(draft) + "\n```",
        pack,
        formatted,
    )

    assert result.case_id == pack.case_id


def test_unknown_evidence_ids_are_rejected():
    pack = make_evidence_pack()
    formatted = format_evidence_pack(pack)
    draft = make_draft(pack)
    draft["assessment"]["evidence_ids"] = ["INVENTED-999"]

    with pytest.raises(AnalysisOutputError, match="not present in the EvidencePack"):
        validate_analysis_output(json.dumps(draft), pack, formatted)


def test_invalid_json_and_invalid_model_shape_are_rejected():
    pack = make_evidence_pack()
    formatted = format_evidence_pack(pack)
    with pytest.raises(AnalysisOutputError, match="malformed JSON"):
        validate_analysis_output("{", pack, formatted)
    with pytest.raises(AnalysisOutputError, match="did not match"):
        validate_analysis_output(json.dumps({"assessment": "TEST"}), pack, formatted)


def test_missing_required_field_reports_schema_location():
    pack = make_evidence_pack()
    formatted = format_evidence_pack(pack)
    draft = make_draft(pack)
    draft.pop("timeline_analysis")

    with pytest.raises(
        RetryableAnalysisOutputError,
        match=r"timeline_analysis \[missing\]",
    ):
        validate_analysis_output(json.dumps(draft), pack, formatted)


def test_invalid_enum_reports_allowed_schema_values():
    pack = make_evidence_pack()
    formatted = format_evidence_pack(pack)
    draft = make_draft(pack)
    draft["assessment"]["outcome"] = "APPROVED"

    with pytest.raises(
        RetryableAnalysisOutputError,
        match=r"assessment.outcome \[literal_error\]",
    ):
        validate_analysis_output(json.dumps(draft), pack, formatted)


def test_model_cannot_change_policy_match_or_invent_policy_wording():
    pack = make_evidence_pack()
    formatted = format_evidence_pack(pack)
    draft = make_draft(pack)
    draft["policy_analysis"]["cited_clauses"][0]["policy_wording"] = (
        "TEST RULE fabricated wording"
    )

    with pytest.raises(AnalysisOutputError, match="not present in the cited text"):
        validate_analysis_output(json.dumps(draft), pack, formatted)

    draft = make_draft(pack)
    draft["policy_analysis"]["cited_clauses"][0]["found_in_policy"] = False
    with pytest.raises(AnalysisOutputError, match="changed the cited-clause"):
        validate_analysis_output(json.dumps(draft), pack, formatted)


def test_high_confidence_is_capped_for_synthetic_or_incomplete_evidence():
    full_pack = make_evidence_pack()
    full_formatted = format_evidence_pack(full_pack)
    high_draft = make_draft(full_pack, confidence="HIGH")
    full_result = validate_analysis_output(
        json.dumps(high_draft), full_pack, full_formatted
    )
    assert full_result.confidence == "LOW"
    assert full_result.needs_human_review

    missing_pack = make_evidence_pack(include_policy=False, include_regulatory=False)
    missing_formatted = format_evidence_pack(missing_pack)
    missing_draft = make_draft(missing_pack, outcome="INSUFFICIENT_EVIDENCE")
    missing_result = validate_analysis_output(
        json.dumps(missing_draft), missing_pack, missing_formatted
    )
    assert missing_result.confidence == "LOW"
    assert missing_result.needs_human_review
    assert missing_result.assessment.outcome == "INSUFFICIENT_EVIDENCE"


def test_guaranteed_outcome_language_is_rejected():
    pack = make_evidence_pack()
    formatted = format_evidence_pack(pack)
    draft = make_draft(pack)
    draft["assessment"]["explanation"] = "The policyholder is guaranteed to win."

    with pytest.raises(AnalysisOutputError, match="guaranteed legal outcome"):
        validate_analysis_output(json.dumps(draft), pack, formatted)
