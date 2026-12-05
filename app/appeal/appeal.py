"""Generate a human-review-required appeal draft from Modules 3 and 4."""
from __future__ import annotations

import json
import re
from typing import Any

from pydantic import ValidationError

from app.analyzer.evidence_formatter import format_evidence_pack
from app.analyzer.schemas import ClaimAnalysis
from app.appeal.prompts import APPEAL_SYSTEM_PROMPT
from app.appeal.schemas import (
    AppealDraft,
    GenerateAppealRequest,
    GeneratedAppeal,
)
from app.reader.schemas import LetterResult, PolicyResult
from app.retriever.schemas import EvidencePack

_FENCE_RE = re.compile(
    r"\A```(?:json)?[ \t]*\r?\n(.*?)\r?\n```[ \t]*\Z",
    re.IGNORECASE | re.DOTALL,
)
_REFERENCE_RE = re.compile(
    r"\b(?:clause|section|rule|regulation|paragraph|para\.?)\s*"
    r"(?:no\.?|number)?\s*\d+(?:\.\d+[A-Za-z]?)?(?:\([A-Za-z0-9]+\))*",
    re.IGNORECASE,
)
_CLAUSE_NUMBER_RE = re.compile(r"\b\d{1,3}(?:\.\d{1,3})+\b")
_LEGAL_SOURCE_RE = re.compile(
    r"\b(?:IRDAI|Insurance Ombudsman|Ombudsman Rules|Master Circular|"
    r"legal provision|legal requirement|regulatory requirement)\b",
    re.IGNORECASE,
)
_CITATION_ID_RE = re.compile(
    r"\b(?:POL|REG|FACT|LETTER|LOW|NOT-FOUND|PACK-STATUS|"
    r"POL-STATUS|POL-MATCH)-[A-Za-z0-9-]+\b",
    re.IGNORECASE,
)
_NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
_PROPER_NAME_PAIR_RE = re.compile(r"\b[A-Z][a-z]{2,}\s+[A-Z][a-z]{2,}\b")
_NAME_AT_START_RE = re.compile(r"\A\s*([A-Z][a-z]{2,})\b")
_GUARANTEED_OUTCOME_RE = re.compile(
    r"\b(?:guaranteed to win|will definitely win|certain to win|"
    r"guaranteed payment|must definitely pay)\b",
    re.IGNORECASE,
)

APPEAL_DISCLAIMER = (
    "Draft only. Review and complete all placeholders before sending. "
    "This is not legal advice and does not guarantee a claim outcome."
)


class AppealUnavailableError(RuntimeError):
    """Raised when Gemini is disabled or unavailable for appeal drafting."""


class AppealModelError(RuntimeError):
    """Raised when the configured model provider fails."""


class AppealInputError(ValueError):
    """Raised when supplied analysis citations do not match the EvidencePack."""


class AppealOutputError(ValueError):
    """Raised when generated appeal points are malformed or unsafe."""


class RetryableAppealOutputError(AppealOutputError):
    """Raised when Gemini output can be corrected with one constrained retry."""


def _call_gemini(system_prompt: str, user_payload: str) -> str:
    from app.analyzer.settings import get_analyzer_settings
    from app.reader.extractor import LLMServiceError, _call_llm

    if get_analyzer_settings().use_fake_llm:
        raise AppealUnavailableError(
            "Appeal generation is unavailable in USE_FAKE_LLM mode; configure Gemini."
        )
    try:
        return _call_llm(system_prompt, [user_payload])
    except LLMServiceError as exc:
        raise AppealModelError(str(exc)) from exc


def _analysis_evidence_ids(analysis: ClaimAnalysis) -> set[str]:
    ids: set[str] = set()

    def collect(value: Any) -> None:
        if isinstance(value, dict):
            evidence_ids = value.get("evidence_ids")
            if isinstance(evidence_ids, list):
                ids.update(item for item in evidence_ids if isinstance(item, str))
            for item in value.values():
                collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)

    collect(analysis.model_dump(mode="json"))
    return ids


def _validate_analysis_evidence(
    evidence_pack: EvidencePack,
    analysis: ClaimAnalysis,
) -> tuple[dict, set[str]]:
    if evidence_pack.case_id != analysis.case_id:
        raise AppealInputError("ClaimAnalysis and EvidencePack case IDs do not match")

    formatted = format_evidence_pack(evidence_pack)
    valid_ids = set(formatted.citations)
    analysis_ids = _analysis_evidence_ids(analysis)
    unknown_ids = sorted(analysis_ids - valid_ids)
    if unknown_ids:
        raise AppealInputError(
            "ClaimAnalysis references evidence not present in the EvidencePack: "
            + ", ".join(unknown_ids)
        )

    for citation in analysis.supporting_evidence + analysis.contradicting_evidence:
        original = formatted.citations.get(citation.evidence_id)
        if original is None or (
            citation.model_dump(mode="json") != original.model_dump(mode="json")
        ):
            raise AppealInputError(
                f"ClaimAnalysis citation {citation.evidence_id} does not match the EvidencePack"
            )
    return formatted.citations, analysis_ids


def _format_optional(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    return value.strip()


def _clean_unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(value.strip() for value in values if value.strip()))


def _build_missing_information(
    request: GenerateAppealRequest,
    insurer_name: str | None,
    claim_number: str | None,
    policy_number: str | None,
) -> list[str]:
    missing = [
        "Policyholder name, postal address, and contact details (the Module 1 "
        "LetterResult schema does not extract these fields).",
        "Grievance-cell postal or email contact details.",
        "Date of submission and policyholder signature.",
    ]
    if not insurer_name:
        missing.append("Insurance company name and grievance-cell mailing address.")
    if not claim_number:
        missing.append("Claim number.")
    if not policy_number:
        missing.append("Policy number.")

    reason = (
        request.letter.rejection_reason_verbatim
        if request.letter is not None
        else request.evidence_pack.letter_summary.rejection_reason_verbatim
    )
    if not reason:
        missing.append("Exact rejection reason from the insurer's letter.")

    if request.letter is not None:
        missing.extend(
            f"Confirm or provide the unreadable/missing letter field: {field}."
            for field in request.letter.unreadable_or_missing
        )
    missing.extend(item.information for item in request.analysis.missing_information)
    missing.extend(request.analysis.questions_for_user)
    return _clean_unique(missing)


def _build_policy_references(
    evidence_pack: EvidencePack,
    analysis: ClaimAnalysis,
    citations: dict,
) -> list[str]:
    referenced_ids: set[str] = set()
    for clause in analysis.policy_analysis.cited_clauses:
        referenced_ids.update(clause.evidence_ids)
    for mismatch in analysis.policy_analysis.mismatches:
        referenced_ids.update(mismatch.evidence_ids)

    references = []
    seen: set[tuple[str | None, str | None, str]] = set()
    policy_records = list(evidence_pack.policy_evidence)
    policy_records.extend(
        matched
        for status in evidence_pack.cited_clauses_status
        for matched in status.matched_items
    )
    for evidence_id, citation in citations.items():
        if evidence_id not in referenced_ids or citation.evidence_type != "policy":
            continue
        item = next(
            (
                source for source in policy_records
                if source.verbatim == citation.excerpt
                and (source.clause_ref or source.kind) == citation.section_label
                and (str(source.page) if source.page is not None else None) == citation.page
            ),
            None,
        )
        if item is None:
            continue
        identity = (
            item.clause_ref,
            str(item.page) if item.page is not None else None,
            item.verbatim or "",
        )
        if identity in seen:
            continue
        seen.add(identity)
        clause_ref = item.clause_ref
        if clause_ref:
            label = (
                clause_ref
                if clause_ref.casefold().startswith("clause")
                else f"Clause {clause_ref}"
            )
        else:
            label = "Policy extract"
        page = f", page {item.page}" if item.page is not None else ""
        wording = item.verbatim or ""
        references.append(f"{label}{page}: {wording}")
    return references


def _build_regulatory_references(
    evidence_pack: EvidencePack,
    analysis: ClaimAnalysis,
    citations: dict,
) -> list[str]:
    relevant_ids = {
        evidence_id
        for statement in analysis.regulatory_analysis.relevant_provisions
        for evidence_id in statement.evidence_ids
    }
    references = []
    for index, item in enumerate(evidence_pack.regulatory_evidence, 1):
        evidence_id = f"REG-{index:03d}"
        if (
            evidence_id not in relevant_ids
            or evidence_id not in citations
            or not item.answers_topic
            or item.confidence == "low"
        ):
            continue
        details = [item.title]
        if item.authority:
            details.append(item.authority)
        if item.section_label:
            details.append(item.section_label)
        if item.pages:
            details.append(f"pages {item.pages}")
        if item.effective_date:
            details.append(f"effective date as supplied: {item.effective_date}")
        references.append("Retrieved reference (verify current applicability): " + "; ".join(details))
    return references


def _validate_model_output(
    raw_output: str,
    allowed_evidence_ids: set[str],
    source_text: str,
) -> AppealDraft:
    if not isinstance(raw_output, str) or not raw_output.strip():
        raise RetryableAppealOutputError("Gemini returned an empty appeal response")
    text = raw_output.strip()
    fence = _FENCE_RE.fullmatch(text)
    if fence:
        text = fence.group(1).strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RetryableAppealOutputError(
            f"Gemini returned malformed JSON at line {exc.lineno}, "
            f"column {exc.colno}: {exc.msg}"
        ) from exc
    try:
        draft = AppealDraft.model_validate(parsed)
    except ValidationError as exc:
        issues = "; ".join(
            ".".join(str(part) for part in error["loc"]) + ": " + error["msg"]
            for error in exc.errors(include_input=False, include_url=False)
        )
        raise RetryableAppealOutputError(
            "Gemini response did not match the appeal schema: " + issues
        ) from exc

    for point in draft.response_points:
        unknown_ids = sorted(set(point.evidence_ids) - allowed_evidence_ids)
        if unknown_ids:
            raise RetryableAppealOutputError(
                "Gemini referenced evidence IDs not present in ClaimAnalysis: "
                + ", ".join(unknown_ids)
            )
        if (
            _REFERENCE_RE.search(point.text)
            or _CLAUSE_NUMBER_RE.search(point.text)
            or _LEGAL_SOURCE_RE.search(point.text)
            or _CITATION_ID_RE.search(point.text)
        ):
            raise RetryableAppealOutputError(
                "Gemini included a policy or legal citation in prose; "
                "the application adds only source-verified references."
            )
        if _GUARANTEED_OUTCOME_RE.search(point.text):
            raise RetryableAppealOutputError(
                "Gemini response contains guaranteed-outcome language"
            )
        for number in _NUMBER_RE.findall(point.text):
            normalized = number.replace(",", "")
            if number not in source_text and normalized not in source_text:
                raise RetryableAppealOutputError(
                    "Gemini included a number not present in the supplied sources"
                )
        source_folded = source_text.casefold()
        unsupported_name = next(
            (
                match.group(0)
                for match in _PROPER_NAME_PAIR_RE.finditer(point.text)
                if match.group(0).casefold() not in source_folded
            ),
            None,
        )
        if unsupported_name:
            raise RetryableAppealOutputError(
                "Gemini included a name not present in the supplied sources"
            )
        first_word = _NAME_AT_START_RE.match(point.text)
        if (
            first_word
            and first_word.group(1).casefold() not in {
                "a", "an", "as", "based", "because", "for", "from", "given",
                "however", "i", "if", "it", "our", "please", "the", "these",
                "this", "we", "when", "while",
            }
            and first_word.group(1).casefold() not in source_folded
        ):
            raise RetryableAppealOutputError(
                "Gemini included a name not present in the supplied sources"
            )
    return draft


def _render_appeal(
    request: GenerateAppealRequest,
    draft: AppealDraft,
    citations: dict,
) -> GeneratedAppeal:
    summary = request.evidence_pack.letter_summary
    insurer_name = _format_optional(
        (request.letter.insurer_name if request.letter else None)
        or summary.insurer_name
        or (request.policy.insurer_name if request.policy else None)
    )
    claim_number = _format_optional(
        (request.letter.claim_number if request.letter else None)
        or summary.claim_number
    )
    policy_number = _format_optional(
        (request.letter.policy_number if request.letter else None)
        or (request.policy.policy_number if request.policy else None)
        or summary.policy_number
    )
    letter_date = _format_optional(
        (request.letter.letter_date if request.letter else None)
        or summary.letter_date
    )
    rejection_reason = _format_optional(
        (request.letter.rejection_reason_verbatim if request.letter else None)
        or summary.rejection_reason_verbatim
    )

    recipient = (
        f"Grievance Redressal Officer, {insurer_name}"
        if insurer_name
        else "Grievance Redressal Officer, [Insurance company name]"
    )
    subject = "Request for reconsideration of health insurance claim"
    if claim_number:
        subject += f" {claim_number}"

    reference_details = []
    if claim_number:
        reference_details.append(f"Claim number: {claim_number}")
    if policy_number:
        reference_details.append(f"Policy number: {policy_number}")
    if letter_date:
        reference_details.append(f"Rejection letter date: {letter_date}")
    hospital_name = request.letter.hospital_name if request.letter else None
    if hospital_name:
        reference_details.append(f"Hospital: {hospital_name}")

    assessment = request.analysis.assessment.outcome
    assessment_note = {
        "LIKELY_SUPPORTED": (
            "The preliminary assessment indicates that the stated reason has some "
            "support in the materials reviewed. I nevertheless request a review of "
            "the complete claim file and clarification of any additional information "
            "that could be considered."
        ),
        "POSSIBLY_UNSUPPORTED": (
            "The preliminary assessment indicates that the stated reason may warrant "
            "re-examination. This is not a finding that the rejection was incorrect "
            "or a guarantee of claim payment."
        ),
        "INSUFFICIENT_EVIDENCE": (
            "The information currently available is insufficient to determine whether "
            "the rejection was correct. I request review of the complete record and "
            "clarification of any further information needed."
        ),
        "CONFLICTING_EVIDENCE": (
            "The materials currently available appear to contain conflicting "
            "information. I request that the relevant records be reconciled as part "
            "of the review."
        ),
    }[assessment]

    body_parts = [
        "Dear Sir/Madam,",
        "I am writing to request a review of the decision concerning the claim "
        "identified above.",
    ]
    if rejection_reason:
        body_parts.append(
            "The rejection reason recorded in the information provided is: "
            f"“{rejection_reason}”"
        )
    else:
        body_parts.append(
            "The exact rejection reason is not available in the supplied materials."
        )
    body_parts.append(assessment_note)
    if assessment == "POSSIBLY_UNSUPPORTED" and any(
        re.search(r"\b(?:continuity|continuous|policy history|renewal|portability|break)\b",
                  item.information, re.IGNORECASE)
        for item in request.analysis.missing_information
    ):
        body_parts.append(
            "Any coverage-duration estimate should be confirmed against the complete "
            "renewal and portability history, including any gaps; continuity is not "
            "verified by the information currently supplied."
        )
    body_parts.extend(point.text.strip() for point in draft.response_points)

    policy_references = _build_policy_references(
        request.evidence_pack, request.analysis, citations
    )
    if policy_references:
        body_parts.append(
            "Relevant policy wording identified in the supplied evidence:\n"
            + "\n".join(f"- {reference}" for reference in policy_references)
        )

    regulatory_references = _build_regulatory_references(
        request.evidence_pack, request.analysis, citations
    )
    if regulatory_references:
        body_parts.append(
            "Relevant regulatory material retrieved for reference only:\n"
            + "\n".join(f"- {reference}" for reference in regulatory_references)
        )

    body_parts.extend([
        "Please reconsider the claim in light of the records submitted with this "
        "request and provide your decision in writing.",
        "If the rejection is maintained, please provide a detailed written "
        "explanation identifying the specific policy wording relied upon, how it "
        "applies to the facts and records considered, and any information that "
        "could affect the decision.",
    ])
    appeal_body = "\n\n".join(body_parts)

    supporting_documents = ["Copy of the rejection letter, if available"]
    if request.evidence_pack.policy_evidence:
        supporting_documents.append(
            "Relevant policy schedule and wording, if available"
        )
    if request.letter is not None:
        supporting_documents.extend(request.letter.documents_requested)
    supporting_documents = _clean_unique(supporting_documents)

    missing_information = _build_missing_information(
        request, insurer_name, claim_number, policy_number
    )
    plain_text_parts = [
        "DRAFT — FOR POLICYHOLDER REVIEW; NOT SUBMITTED AUTOMATICALLY",
        recipient,
        "Subject: " + subject,
    ]
    if reference_details:
        plain_text_parts.append("References:\n" + "\n".join(reference_details))
    plain_text_parts.extend([
        appeal_body,
        "Supporting documents (attach only if available):\n"
        + "\n".join(f"- {item}" for item in supporting_documents),
        "Yours faithfully,\n[Policyholder name]\n[Postal address]\n"
        "[Phone/email]\n[Date]",
        "PREPARATION CHECKLIST — remove this section before sending:\n"
        + "\n".join(f"- {item}" for item in missing_information),
        APPEAL_DISCLAIMER,
    ])
    return GeneratedAppeal(
        recipient=recipient,
        subject=subject,
        reference_details=reference_details,
        appeal_body=appeal_body,
        supporting_documents=supporting_documents,
        missing_information=missing_information,
        disclaimer=APPEAL_DISCLAIMER,
        human_review_required=True,
        plain_text_letter="\n\n".join(plain_text_parts),
    )


def generate_appeal(
    evidence_pack: EvidencePack,
    analysis: ClaimAnalysis,
    *,
    letter: LetterResult | None = None,
    policy: PolicyResult | None = None,
) -> GeneratedAppeal:
    request = GenerateAppealRequest(
        evidence_pack=evidence_pack,
        analysis=analysis,
        letter=letter,
        policy=policy,
    )
    citations, analysis_ids = _validate_analysis_evidence(evidence_pack, analysis)
    payload = {
        "assessment": analysis.assessment.model_dump(mode="json"),
        "rejection_analysis": analysis.rejection_analysis.model_dump(mode="json"),
        "policy_analysis": analysis.policy_analysis.model_dump(mode="json"),
        "regulatory_analysis": analysis.regulatory_analysis.model_dump(mode="json"),
        "timeline_analysis": analysis.timeline_analysis.model_dump(mode="json"),
        "supporting_evidence": [
            item.model_dump(mode="json") for item in analysis.supporting_evidence
        ],
        "contradicting_evidence": [
            item.model_dump(mode="json") for item in analysis.contradicting_evidence
        ],
        "missing_information": [
            item.model_dump(mode="json") for item in analysis.missing_information
        ],
        "questions_for_user": analysis.questions_for_user,
        "evidence_pack": evidence_pack.model_dump(mode="json"),
        "module1_letter": letter.model_dump(mode="json") if letter else None,
        "module1_policy": policy.model_dump(mode="json") if policy else None,
    }
    system_prompt = (
        APPEAL_SYSTEM_PROMPT
        + "\n\nJSON schema for the required response:\n"
        + json.dumps(AppealDraft.model_json_schema(), ensure_ascii=False)
    )
    user_payload = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    raw_output = _call_gemini(system_prompt, user_payload)
    try:
        draft = _validate_model_output(raw_output, analysis_ids, user_payload)
    except RetryableAppealOutputError as first_error:
        retry_prompt = (
            system_prompt
            + "\n\nYour previous response failed validation. Return a corrected "
            "JSON object only. Preserve the supplied assessment and use only "
            "evidence IDs from the ClaimAnalysis. Validation issue: "
            + str(first_error)
        )
        retry_output = _call_gemini(retry_prompt, user_payload)
        try:
            draft = _validate_model_output(retry_output, analysis_ids, user_payload)
        except RetryableAppealOutputError as retry_error:
            raise RetryableAppealOutputError(
                f"Gemini response remained invalid after one retry: {retry_error}"
            ) from retry_error
    return _render_appeal(request, draft, citations)


__all__ = [
    "AppealInputError",
    "AppealModelError",
    "AppealOutputError",
    "AppealUnavailableError",
    "generate_appeal",
]
