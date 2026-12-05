"""Assemble an evidence-only pack from reader outputs and the existing KB."""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import date, datetime, timezone
from typing import Optional

from app.kb.kb import KBChunk, KnowledgeBase
from app.kb.embeddings import EmbeddingQuotaError
from app.reader.schemas import LetterResult, PolicyResult
from app.retriever.facts import compute_facts
from app.retriever.hybrid import (
    retrieve_insurer_policy_evidence,
    retrieve_ombudsman_decision_evidence,
    retrieve_regulatory_evidence,
)
from app.retriever.policy_matcher import match_policy
from app.retriever.query_builder import build_queries
from app.retriever.schemas import (
    EvidencePack,
    KBInfo,
    KBSourceInfo,
    LetterSummary,
    QueryUsed,
)

logger = logging.getLogger(__name__)


def _normalise_identifier(value: Optional[str]) -> str:
    return " ".join(str(value or "").casefold().split())


def _applicable_policy_source(
    chunks: list[KBChunk],
    policy: Optional[PolicyResult],
) -> tuple[str, Optional[set[str]], Optional[str]]:
    sources = {}
    for chunk in chunks:
        if chunk.knowledge_category == "insurer_policy":
            sources.setdefault(chunk.source_id, chunk)
    if not sources:
        return "no_matching_policy", None, None

    if policy is None or not policy.insurer_name or not policy.product_name:
        return (
            "requires_human_verification",
            None,
            "Confirm the insurer and product against the uploaded policy before selecting a policy-KB version.",
        )

    matching = [
        chunk for chunk in sources.values()
        if _normalise_identifier(chunk.insurer) == _normalise_identifier(policy.insurer_name)
        and _normalise_identifier(chunk.product_name) == _normalise_identifier(policy.product_name)
    ]
    if not matching:
        return (
            "no_matching_policy",
            None,
            "No insurer policy-KB source matched the uploaded insurer and product; verify the uploaded policy directly.",
        )

    if not policy.uin or not policy.policy_start_date:
        return (
            "requires_human_verification",
            None,
            "The uploaded policy UIN and start date are both required to establish which policy-KB version applies.",
        )

    try:
        policy_start = date.fromisoformat(policy.policy_start_date)
    except ValueError:
        return (
            "requires_human_verification",
            None,
            "The uploaded policy start date is not a valid ISO date; verify the applicable policy version.",
        )

    matching_uin = [
        chunk for chunk in matching
        if _normalise_identifier(chunk.uin) == _normalise_identifier(policy.uin)
    ]
    if not matching_uin:
        return (
            "requires_human_verification",
            None,
            "No insurer policy-KB version matches the uploaded policy UIN; verify the original policy wording.",
        )

    dated_versions: dict[tuple[date, str], list[KBChunk]] = {}
    for chunk in matching_uin:
        try:
            effective_date = date.fromisoformat(
                chunk.effective_date if isinstance(chunk.effective_date, str) else ""
            )
        except ValueError:
            continue
        if effective_date <= policy_start:
            version_key = _normalise_identifier(chunk.version)
            dated_versions.setdefault((effective_date, version_key), []).append(chunk)

    if not dated_versions:
        return (
            "requires_human_verification",
            None,
            "No matching UIN version has a valid effective date on or before the uploaded policy start date.",
        )

    latest_effective_date = max(effective for effective, _ in dated_versions)
    latest_versions = [
        (version_key, version_chunks)
        for (effective, version_key), version_chunks in dated_versions.items()
        if effective == latest_effective_date
    ]
    if len(latest_versions) != 1:
        return (
            "requires_human_verification",
            None,
            "Multiple policy-KB versions match the same UIN and effective date; human verification is required.",
        )
    _, version_chunks = latest_versions[0]
    if any(
        _normalise_identifier(chunk.document_status)
        in {"draft", "unpublished", "not approved"}
        for chunk in version_chunks
    ):
        return (
            "requires_human_verification",
            None,
            "The matching policy-KB document is marked as a draft or unpublished; verify the authoritative wording.",
        )
    doc_types = [chunk.doc_type for chunk in version_chunks]
    if len(doc_types) != len(set(doc_types)):
        return (
            "requires_human_verification",
            None,
            "Multiple documents of the same type match one policy version; human verification is required.",
        )
    return "matched", {chunk.source_id for chunk in version_chunks}, None


def _case_id(letter: LetterResult, policy: Optional[PolicyResult]) -> str:
    canonical = {
        "letter": letter.model_dump(mode="json"),
        "policy": policy.model_dump(mode="json") if policy is not None else None,
    }
    payload = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def build_evidence_pack(
    letter: LetterResult,
    policy: Optional[PolicyResult],
    keyword_only: bool = False,
    *,
    kb: Optional[KnowledgeBase] = None,
    additional_queries: Optional[list[tuple[str, str]]] = None,
) -> EvidencePack:
    """Build an evidence pack; this module does not interpret or advise."""
    if not isinstance(letter, LetterResult):
        letter = LetterResult.model_validate(letter)
    if policy is not None and not isinstance(policy, PolicyResult):
        policy = PolicyResult.model_validate(policy)
    knowledge_base = kb or KnowledgeBase()
    queries = build_queries(letter)
    if additional_queries:
        queries.extend(
            (topic, query[:200])
            for topic, query in additional_queries[:3]
            if topic.strip() and query.strip()
        )

    stats = knowledge_base.stats()
    chunks = knowledge_base.all_chunks()
    policy_kb_status, policy_source_id, policy_kb_reason = _applicable_policy_source(
        chunks, policy
    )
    has_ombudsman_decisions = any(
        chunk.knowledge_category == "regulatory"
        and chunk.doc_type == "ombudsman_award"
        for chunk in chunks
    )

    def retrieve_all(use_keyword_only: bool):
        return (
            retrieve_regulatory_evidence(
                knowledge_base, queries, keyword_only=use_keyword_only,
            ),
            retrieve_ombudsman_decision_evidence(
                knowledge_base, queries, keyword_only=use_keyword_only,
            ) if has_ombudsman_decisions else [],
            retrieve_insurer_policy_evidence(
                knowledge_base,
                queries,
                policy_source_id,
                keyword_only=use_keyword_only,
            ) if policy_source_id else [],
        )

    warnings: list[str] = []
    try:
        retrieval, ombudsman_decisions, insurer_policy_evidence = retrieve_all(keyword_only)
    except EmbeddingQuotaError:
        logger.warning("Embedding quota reached; retrying retrieval without vector search")
        retrieval, ombudsman_decisions, insurer_policy_evidence = retrieve_all(True)
        keyword_only = True
        warnings.append("Embedding quota reached, used keyword search only")

    if policy_kb_status == "requires_human_verification" and policy_kb_reason:
        warnings.append(policy_kb_reason)
    elif policy_kb_status == "no_matching_policy" and policy_kb_reason:
        warnings.append(policy_kb_reason)

    source_info = []
    seen_sources: set[str] = set()
    for chunk in chunks:
        if chunk.source_id in seen_sources:
            continue
        seen_sources.add(chunk.source_id)
        source_info.append(KBSourceInfo(
            source_id=chunk.source_id,
            title=chunk.title,
            knowledge_category=chunk.knowledge_category,
            insurer=chunk.insurer,
            product_name=chunk.product_name,
            uin=chunk.uin,
            publication_date=chunk.publication_date,
            effective_date=chunk.effective_date,
            version=chunk.version,
            document_status=chunk.document_status,
            url=chunk.url,
        ))

    policy_match = match_policy(policy, letter)
    if letter.needs_user_action:
        warnings.append("The letter extraction flagged that user action may be needed")
    category = getattr(letter.rejection_category, "value", letter.rejection_category)
    if category in ("unclear", "other"):
        warnings.append(f"The rejection category is {category}")
    if policy is None:
        warnings.append("Policy document was not provided")
    if any(not item["found_in_policy"] for item in policy_match["cited_clauses_status"]):
        warnings.append("One or more cited clauses were not found in the provided policy")
    if not knowledge_base.is_ready():
        warnings.append("Knowledge base has not been built or contains no chunks")

    action_reasons = []
    if policy_kb_status in ("requires_human_verification", "no_matching_policy") and policy_kb_reason:
        action_reasons.append(policy_kb_reason)
    if policy is None:
        action_reasons.append("Provide the policy document to retrieve policy clauses.")
    if not knowledge_base.is_ready():
        action_reasons.append("Build the knowledge base before retrieving official text.")
    if category == "unclear":
        action_reasons.append("Clarify the rejection category from the letter.")
    if letter.needs_user_action and letter.user_action_reason:
        action_reasons.append(letter.user_action_reason)
    if letter.needs_user_action and not letter.user_action_reason:
        action_reasons.append("Review the reader's user-action note for the letter.")

    return EvidencePack(
        created_at=datetime.now(timezone.utc),
        case_id=_case_id(letter, policy),
        letter_summary=LetterSummary(
            insurer_name=letter.insurer_name,
            claim_number=letter.claim_number,
            policy_number=letter.policy_number,
            rejection_category=str(category),
            rejection_reason_verbatim=letter.rejection_reason_verbatim,
            language=letter.language,
            claimed_amount=letter.claimed_amount,
            rejected_amount=letter.rejected_amount,
            letter_date=letter.letter_date,
        ),
        policy_evidence=policy_match["policy_evidence"],
        insurer_policy_evidence=insurer_policy_evidence,
        policy_kb_applicability_status=policy_kb_status,
        policy_kb_verification_reason=policy_kb_reason,
        cited_clauses_status=policy_match["cited_clauses_status"],
        regulatory_evidence=retrieval["regulatory_evidence"],
        ombudsman_decision_evidence=ombudsman_decisions,
        topics_found=retrieval["topics_found"],
        not_found_topics=retrieval["not_found_topics"],
        low_confidence_hits=retrieval["low_confidence_hits"],
        computed_facts=compute_facts(letter, policy),
        queries_used=[QueryUsed(topic=topic, query=query) for topic, query in queries],
        kb_info=KBInfo(
            embed_model=stats.embed_model,
            last_updated=stats.last_updated,
            sources=source_info,
        ),
        mode=retrieval["mode"],
        policy_missing=policy_match["policy_missing"],
        warnings=list(dict.fromkeys(warnings)),
        needs_user_action=bool(action_reasons),
        user_action_reason=" ".join(action_reasons) or None,
    )
