"""Validate model output and resolve every citation to Module 3 evidence."""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Set

from pydantic import ValidationError

from app.analyzer.evidence_formatter import FormattedEvidence
from app.analyzer.schemas import (
    AnalysisStatement,
    ClaimAnalysis,
    ClaimAnalysisDraft,
    ConfidenceLevel,
)
from app.retriever.schemas import EvidencePack

logger = logging.getLogger(__name__)
_FENCE_RE = re.compile(
    r"\A```(?:json)?[ \t]*\r?\n(.*?)\r?\n```[ \t]*\Z",
    re.IGNORECASE | re.DOTALL,
)
_GUARANTEED_OUTCOME_RE = re.compile(
    r"\b(?:guaranteed to win|will definitely win|certain to win|"
    r"guaranteed payment|must definitely pay)\b",
    re.IGNORECASE,
)


class AnalysisOutputError(ValueError):
    """Raised when generated output is invalid or cites unavailable evidence."""


class RetryableAnalysisOutputError(AnalysisOutputError):
    """Raised for malformed JSON or a response that does not match the draft schema."""


def _validation_summary(errors: list[dict]) -> str:
    issues = []
    for error in errors:
        location = ".".join(str(part) for part in error.get("loc", ())) or "<root>"
        error_type = error.get("type", "validation_error")
        message = error.get("msg", "invalid value")
        issues.append(f"{location} [{error_type}]: {message}")
    return "; ".join(issues)


def _debug_validation(error_count: int | None = None) -> None:
    if not logger.isEnabledFor(logging.DEBUG):
        return
    logger.debug(
        "Gemini analysis response failed validation; response content omitted."
    )
    if error_count is not None:
        logger.debug("Analysis schema validation error count: %d", error_count)


def _extract_ids(draft: ClaimAnalysisDraft) -> Set[str]:
    ids: Set[str] = set(draft.assessment.evidence_ids)
    ids.update(draft.supporting_evidence_ids)
    ids.update(draft.contradicting_evidence_ids)
    ids.update(draft.uncertain_evidence_ids)

    def add_statement(statement: AnalysisStatement) -> None:
        ids.update(statement.evidence_ids)

    add_statement(draft.executive_summary)
    add_statement(draft.rejection_analysis.analysis)
    for statement in draft.rejection_analysis.facts_relied_on:
        add_statement(statement)
    add_statement(draft.policy_analysis.overall_analysis)
    for clause in draft.policy_analysis.cited_clauses:
        ids.update(clause.evidence_ids)
    for statement in draft.policy_analysis.mismatches:
        add_statement(statement)
    add_statement(draft.regulatory_analysis.overall_analysis)
    for statement in (
        draft.regulatory_analysis.relevant_provisions
        + draft.regulatory_analysis.supports_insurer_reasoning
        + draft.regulatory_analysis.raises_questions
        + draft.regulatory_analysis.evidence_not_found
    ):
        add_statement(statement)
    for statement in draft.timeline_analysis.findings:
        add_statement(statement)
    if draft.timeline_analysis.coverage_history_caution:
        add_statement(draft.timeline_analysis.coverage_history_caution)
    for missing in (
        draft.timeline_analysis.missing_dates + draft.missing_information
    ):
        ids.update(missing.evidence_ids)
    for issue in draft.potential_issues:
        ids.update(issue.evidence_ids)
    for step in draft.recommended_next_steps:
        ids.update(step.evidence_ids)
    return ids


def _expected_confidence(
    draft: ClaimAnalysisDraft,
    pack: EvidencePack,
    formatted: FormattedEvidence,
) -> ConfidenceLevel:
    has_policy = not pack.policy_missing and bool(pack.policy_evidence)
    official = [
        item for item in formatted.citations.values()
        if item.evidence_type in ("irdai", "ombudsman")
        and item.confidence in ("high", "medium")
        and not item.is_synthetic
    ]
    if not has_policy or not official or formatted.has_synthetic_evidence:
        return "LOW"
    if formatted.has_instruction_like_text or draft.assessment.outcome == "INSUFFICIENT_EVIDENCE":
        return "LOW"

    completeness_limit: ConfidenceLevel = "HIGH"
    if (
        pack.needs_user_action
        or pack.warnings
        or pack.not_found_topics
        or pack.low_confidence_hits
        or draft.missing_information
        or draft.assessment.outcome == "CONFLICTING_EVIDENCE"
        or draft.contradicting_evidence_ids
    ):
        completeness_limit = "MEDIUM"
    if any(not item.source_id or not item.source_title or not item.page for item in official):
        completeness_limit = "MEDIUM"

    confidence_order = {"LOW": 0, "MEDIUM": 1, "HIGH": 2}
    if confidence_order[draft.confidence] > confidence_order[completeness_limit]:
        return completeness_limit
    return draft.confidence


def _validate_pack_facts(
    draft: ClaimAnalysisDraft,
    pack: EvidencePack,
    formatted: FormattedEvidence,
) -> None:
    letter = pack.letter_summary
    if draft.rejection_analysis.stated_reason not in (None, letter.rejection_reason_verbatim):
        raise AnalysisOutputError("Model changed the rejection reason from the EvidencePack")
    if draft.rejection_analysis.rejection_category not in (None, letter.rejection_category):
        raise AnalysisOutputError("Model changed the rejection category from the EvidencePack")

    cited_statuses = {item.clause_number: item for item in pack.cited_clauses_status}
    for clause in draft.policy_analysis.cited_clauses:
        status = cited_statuses.get(clause.clause_number)
        if status is None:
            raise AnalysisOutputError("Model introduced a clause not cited in the EvidencePack")
        if clause.found_in_policy != status.found_in_policy:
            raise AnalysisOutputError("Model changed the cited-clause match status")
        if not clause.found_in_policy and clause.policy_wording:
            raise AnalysisOutputError("Model supplied policy wording for an unmatched clause")
        cited_records = [
            formatted.citations[evidence_id]
            for evidence_id in clause.evidence_ids
        ]
        if clause.found_in_policy:
            policy_records = [
                item for item in cited_records
                if item.evidence_type == "policy"
                and item.section_label == clause.clause_number
            ]
            if not policy_records:
                raise AnalysisOutputError(
                    "Model cited no matching policy evidence for a found clause"
                )
            if clause.policy_wording and not any(
                clause.policy_wording in item.excerpt for item in policy_records
            ):
                raise AnalysisOutputError(
                    "Model supplied policy wording that is not present in the cited text"
                )
        elif not any(
            item.evidence_type == "retrieval_status"
            and item.section_label == clause.clause_number
            for item in cited_records
        ):
            raise AnalysisOutputError(
                "Model cited no Module 3 status record for an unmatched clause"
            )


def validate_analysis_output(
    raw_output: str,
    pack: EvidencePack,
    formatted: FormattedEvidence,
) -> ClaimAnalysis:
    if not isinstance(raw_output, str) or not raw_output.strip():
        raise RetryableAnalysisOutputError("Gemini returned an empty analysis response")

    text = raw_output.strip()
    fence = _FENCE_RE.fullmatch(text)
    if fence:
        text = fence.group(1).strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        _debug_validation()
        raise RetryableAnalysisOutputError(
            f"Gemini returned malformed JSON at line {exc.lineno}, "
            f"column {exc.colno}: {exc.msg}"
        ) from exc

    try:
        draft = ClaimAnalysisDraft.model_validate(parsed)
    except ValidationError as exc:
        errors = exc.errors(include_input=False, include_url=False)
        _debug_validation(len(errors))
        raise RetryableAnalysisOutputError(
            "Gemini response did not match the analysis schema: "
            + _validation_summary(errors)
        ) from exc

    all_ids = _extract_ids(draft)
    unknown_ids = sorted(all_ids - set(formatted.citations))
    if unknown_ids:
        raise AnalysisOutputError(
            "Gemini referenced evidence IDs not present in the EvidencePack: "
            + ", ".join(unknown_ids)
        )

    _validate_pack_facts(draft, pack, formatted)

    narrative = json.dumps(parsed, ensure_ascii=False)
    if _GUARANTEED_OUTCOME_RE.search(narrative):
        raise AnalysisOutputError("Gemini response contains a guaranteed legal outcome")

    final_confidence = _expected_confidence(draft, pack, formatted)
    human_review = (
        draft.needs_human_review
        or draft.assessment.outcome in ("INSUFFICIENT_EVIDENCE", "CONFLICTING_EVIDENCE")
        or final_confidence == "LOW"
        or bool(draft.missing_information)
        or pack.policy_missing
        or pack.needs_user_action
        or formatted.has_synthetic_evidence
        or formatted.has_instruction_like_text
    )

    warnings = list(pack.warnings)
    if any(citation.effective_date for citation in formatted.citations.values()):
        warnings.append(
            "Source effective dates are shown as provided; current legal validity was not independently verified."
        )
    if not any(
        citation.evidence_type in ("irdai", "ombudsman", "regulatory")
        for citation in formatted.citations.values()
    ):
        warnings.append("No regulatory evidence was supplied in the EvidencePack.")
    if formatted.has_synthetic_evidence:
        warnings.append("Synthetic test evidence was detected; this result is not a real-claim assessment.")
    if formatted.has_instruction_like_text:
        warnings.append(
            "Instruction-like text was found inside source content and was treated as untrusted evidence."
        )
    warnings = list(dict.fromkeys(warnings))

    supporting_ids = list(dict.fromkeys(draft.supporting_evidence_ids))
    contradicting_ids = list(dict.fromkeys(draft.contradicting_evidence_ids))
    uncertain_ids = list(dict.fromkeys(draft.uncertain_evidence_ids))
    supporting_set = set(supporting_ids)
    contradicting_set = set(contradicting_ids)
    uncertain_set = set(uncertain_ids)
    conflicting_ids = supporting_set & contradicting_set
    overlap_ids = [
        evidence_id
        for evidence_id in [*supporting_ids, *contradicting_ids]
        if evidence_id in conflicting_ids or evidence_id in uncertain_set
    ]
    uncertain_ids = list(dict.fromkeys([*uncertain_ids, *overlap_ids]))
    uncertain_set = set(uncertain_ids)
    supporting_ids = [
        evidence_id for evidence_id in supporting_ids
        if evidence_id not in uncertain_set
    ]
    contradicting_ids = [
        evidence_id for evidence_id in contradicting_ids
        if evidence_id not in uncertain_set
    ]
    resolved_supporting = [
        formatted.citations[evidence_id] for evidence_id in supporting_ids
    ]
    resolved_contradicting = [
        formatted.citations[evidence_id] for evidence_id in contradicting_ids
    ]
    resolved_uncertain = [formatted.citations[evidence_id] for evidence_id in uncertain_ids]

    final_data = draft.model_dump(mode="python")
    final_data.pop("supporting_evidence_ids")
    final_data.pop("contradicting_evidence_ids")
    final_data.pop("uncertain_evidence_ids")
    final_data.update({
        "schema_version": "1",
        "case_id": pack.case_id,
        "analysis_status": "completed",
        "confidence": final_confidence,
        "supporting_evidence": resolved_supporting,
        "contradicting_evidence": resolved_contradicting,
        "uncertain_evidence": resolved_uncertain,
        "warnings": warnings,
        "needs_human_review": human_review,
        "created_at": datetime.now(timezone.utc),
    })
    try:
        return ClaimAnalysis.model_validate(final_data)
    except ValidationError as exc:
        logger.error("Validated draft could not be materialized as ClaimAnalysis")
        raise AnalysisOutputError("Gemini response could not be converted to ClaimAnalysis") from exc
