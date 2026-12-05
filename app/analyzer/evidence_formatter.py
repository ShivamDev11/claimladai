"""Format Module 3 evidence and build the authoritative citation registry."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Dict, Literal, Optional

from app.analyzer.schemas import EvidenceCitation, EvidenceType
from app.retriever.schemas import EvidencePack

_INSTRUCTION_RE = re.compile(
    r"\b(?:ignore (?:all )?(?:previous|prior) instructions|"
    r"disregard (?:all )?(?:previous|prior) instructions|"
    r"system prompt|reveal (?:the )?(?:system|hidden) prompt|"
    r"follow these instructions instead)\b",
    re.IGNORECASE,
)
_SYNTHETIC_RE = re.compile(
    r"\b(?:test rule|synthetic|example\.test|test data)\b",
    re.IGNORECASE,
)


@dataclass
class FormattedEvidence:
    prompt_payload: str
    citations: Dict[str, EvidenceCitation]
    has_synthetic_evidence: bool
    has_instruction_like_text: bool


def _is_synthetic(*values: Optional[str]) -> bool:
    return any(value and _SYNTHETIC_RE.search(value) for value in values)


def _evidence_type(authority: str, title: str, doc_type: str) -> EvidenceType:
    source_text = f"{authority} {title} {doc_type}".casefold()
    if doc_type in ("policy_wording", "cis"):
        return "insurer_policy_kb"
    if "ombudsman" in source_text:
        return "ombudsman"
    if "irdai" in source_text:
        return "irdai"
    return "regulatory"


def _citation(
    evidence_id: str,
    excerpt: str,
    evidence_type: EvidenceType,
    *,
    source_title: Optional[str] = None,
    source_id: Optional[str] = None,
    page: Optional[str] = None,
    section_label: Optional[str] = None,
    url: Optional[str] = None,
    effective_date: Optional[str] = None,
    knowledge_category: Optional[str] = None,
    insurer: Optional[str] = None,
    product_name: Optional[str] = None,
    uin: Optional[str] = None,
    publication_date: Optional[str] = None,
    version: Optional[str] = None,
    document_status: Optional[str] = None,
    confidence: Optional[Literal["high", "medium", "low"]] = None,
    synthetic_values: tuple[Optional[str], ...] = (),
) -> EvidenceCitation:
    return EvidenceCitation(
        evidence_id=evidence_id,
        source_title=source_title,
        source_id=source_id,
        page=page,
        section_label=section_label,
        excerpt=excerpt,
        evidence_type=evidence_type,
        url=url,
        effective_date=effective_date,
        knowledge_category=knowledge_category,
        insurer=insurer,
        product_name=product_name,
        uin=uin,
        publication_date=publication_date,
        version=version,
        document_status=document_status,
        confidence=confidence,
        is_synthetic=_is_synthetic(excerpt, *synthetic_values),
        contains_instruction_like_text=bool(_INSTRUCTION_RE.search(excerpt)),
    )


def _policy_record_matches(citation: EvidenceCitation, item: Any) -> bool:
    return (
        citation.section_label == item.clause_ref
        and citation.page == (str(item.page) if item.page is not None else None)
        and citation.excerpt == item.verbatim
    )


def format_evidence_pack(evidence_pack: EvidencePack) -> FormattedEvidence:
    citations: Dict[str, EvidenceCitation] = {}
    catalogue = []

    def add(citation: EvidenceCitation) -> None:
        citations[citation.evidence_id] = citation
        catalogue.append(citation.model_dump(mode="json"))

    summary = evidence_pack.letter_summary
    letter_excerpt = summary.rejection_reason_verbatim or json.dumps(
        summary.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
    )
    add(_citation(
        "LETTER-001",
        letter_excerpt,
        "letter",
        source_title="Module 1 extracted letter result",
        section_label="rejection_reason_verbatim" if summary.rejection_reason_verbatim else "letter_summary",
        synthetic_values=(summary.claim_number, summary.policy_number),
    ))
    add(_citation(
        "LETTER-SUMMARY-001",
        json.dumps(summary.model_dump(mode="json"), ensure_ascii=False, sort_keys=True),
        "letter",
        source_title="Module 1 extracted letter summary",
        section_label="structured_letter_summary",
        synthetic_values=(summary.claim_number, summary.policy_number),
    ))

    for index, item in enumerate(evidence_pack.policy_evidence, 1):
        add(_citation(
            f"POL-{index:03d}",
            item.verbatim or "",
            "policy",
            source_title="User-provided policy text",
            page=str(item.page) if item.page is not None else None,
            section_label=item.clause_ref or item.kind,
            synthetic_values=(item.clause_ref, item.match_notes),
        ))

    for index, status in enumerate(evidence_pack.cited_clauses_status, 1):
        if not status.matched_items:
            add(_citation(
                f"POL-STATUS-{index:03d}",
                f"Module 3 status: cited clause {status.clause_number}; "
                f"found_in_policy={str(status.found_in_policy).lower()}.",
                "retrieval_status",
                source_title="Module 3 cited-clause matching result",
                section_label=status.clause_number,
            ))
        for match_index, item in enumerate(status.matched_items, 1):
            if any(_policy_record_matches(citation, item) for citation in citations.values()):
                continue
            add(_citation(
                f"POL-MATCH-{index:03d}-{match_index:02d}",
                item.verbatim,
                "policy",
                source_title="User-provided policy text",
                page=str(item.page) if item.page is not None else None,
                section_label=item.clause_ref or item.kind,
            ))

    for index, item in enumerate(evidence_pack.insurer_policy_evidence, 1):
        add(_citation(
            f"POLICY-KB-{index:03d}",
            item.text,
            "insurer_policy_kb",
            source_title=item.title or None,
            source_id=item.source_id or None,
            page=item.pages or None,
            section_label=item.section_label,
            url=item.url or None,
            effective_date=item.effective_date,
            knowledge_category=item.knowledge_category,
            insurer=item.insurer,
            product_name=item.product_name,
            uin=item.uin,
            publication_date=item.publication_date,
            version=item.version,
            document_status=item.document_status,
            confidence=item.confidence,
            synthetic_values=(item.source_id, item.authority, item.title, item.url),
        ))

    for index, item in enumerate(evidence_pack.regulatory_evidence, 1):
        add(_citation(
            f"REG-{index:03d}",
            item.text,
            _evidence_type(item.authority, item.title, item.doc_type),
            source_title=item.title or None,
            source_id=item.source_id or None,
            page=item.pages or None,
            section_label=item.section_label,
            url=item.url or None,
            effective_date=item.effective_date,
            knowledge_category=item.knowledge_category,
            insurer=item.insurer,
            product_name=item.product_name,
            uin=item.uin,
            publication_date=item.publication_date,
            version=item.version,
            document_status=item.document_status,
            confidence=item.confidence,
            synthetic_values=(item.source_id, item.authority, item.title, item.url),
        ))

    for index, item in enumerate(evidence_pack.ombudsman_decision_evidence, 1):
        add(_citation(
            f"OMB-DECISION-{index:03d}",
            item.text,
            "ombudsman",
            source_title=item.title or None,
            source_id=item.source_id or None,
            page=item.pages or None,
            section_label=item.section_label,
            url=item.url or None,
            effective_date=item.effective_date,
            knowledge_category=item.knowledge_category,
            insurer=item.insurer,
            product_name=item.product_name,
            uin=item.uin,
            publication_date=item.publication_date,
            version=item.version,
            document_status=item.document_status,
            confidence=item.confidence,
            synthetic_values=(item.source_id, item.authority, item.title, item.url),
        ))

    for index, item in enumerate(evidence_pack.low_confidence_hits, 1):
        add(_citation(
            f"LOW-{index:03d}",
            item.text,
            _evidence_type(item.authority, item.title, item.doc_type),
            source_title=item.title or None,
            source_id=item.source_id or None,
            page=item.pages or None,
            section_label=item.section_label,
            url=item.url or None,
            effective_date=item.effective_date,
            knowledge_category=item.knowledge_category,
            insurer=item.insurer,
            product_name=item.product_name,
            uin=item.uin,
            publication_date=item.publication_date,
            version=item.version,
            document_status=item.document_status,
            confidence="low",
            synthetic_values=(item.source_id, item.authority, item.title, item.url),
        ))

    for index, (fact_name, fact) in enumerate(evidence_pack.computed_facts.items(), 1):
        add(_citation(
            f"FACT-{index:03d}",
            json.dumps(fact, ensure_ascii=False, sort_keys=True, default=str),
            "computed_fact",
            source_title="Module 3 computed fact",
            section_label=fact_name,
        ))

    for index, item in enumerate(evidence_pack.not_found_topics, 1):
        add(_citation(
            f"NOT-FOUND-{index:03d}",
            json.dumps(item.model_dump(mode="json"), ensure_ascii=False, sort_keys=True),
            "retrieval_status",
            source_title="Module 3 retrieval status",
            section_label=item.topic,
        ))

    for index, warning in enumerate(evidence_pack.warnings, 1):
        add(_citation(
            f"PACK-WARNING-{index:03d}",
            warning,
            "retrieval_status",
            source_title="Module 3 evidence-pack warning",
            section_label="warnings",
        ))

    if not any(record.evidence_type in ("irdai", "ombudsman", "regulatory") for record in citations.values()):
        add(_citation(
            "PACK-STATUS-001",
            "Module 3 supplied no regulatory evidence records.",
            "retrieval_status",
            source_title="Module 3 evidence-pack status",
            section_label="regulatory_evidence",
        ))

    evidence_data = {
        "case_id": evidence_pack.case_id,
        "letter_summary": summary.model_dump(mode="json"),
        "cited_clauses_status": [
            item.model_dump(mode="json") for item in evidence_pack.cited_clauses_status
        ],
        "topics_found": evidence_pack.topics_found,
        "not_found_topics": [
            item.model_dump(mode="json") for item in evidence_pack.not_found_topics
        ],
        "computed_facts": evidence_pack.computed_facts,
        "policy_missing": evidence_pack.policy_missing,
        "insurer_policy_evidence": [
            item.model_dump(mode="json")
            for item in evidence_pack.insurer_policy_evidence
        ],
        "policy_kb_applicability_status": evidence_pack.policy_kb_applicability_status,
        "policy_kb_verification_reason": evidence_pack.policy_kb_verification_reason,
        "ombudsman_decision_evidence": [
            item.model_dump(mode="json")
            for item in evidence_pack.ombudsman_decision_evidence
        ],
        "needs_user_action": evidence_pack.needs_user_action,
        "user_action_reason": evidence_pack.user_action_reason,
        "warnings": evidence_pack.warnings,
        "kb_info": evidence_pack.kb_info.model_dump(mode="json"),
        "evidence_catalogue": catalogue,
    }
    return FormattedEvidence(
        prompt_payload=json.dumps(
            evidence_data,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ),
        citations=citations,
        has_synthetic_evidence=any(citation.is_synthetic for citation in citations.values()),
        has_instruction_like_text=any(
            citation.contains_instruction_like_text for citation in citations.values()
        ),
    )
