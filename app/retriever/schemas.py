"""Pydantic response models for the Retriever evidence pack."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from app.reader.schemas import LetterResult, PolicyResult


class LetterSummary(BaseModel):
    insurer_name: Optional[str] = None
    claim_number: Optional[str] = None
    policy_number: Optional[str] = None
    rejection_category: str
    rejection_reason_verbatim: Optional[str] = None
    language: str
    claimed_amount: Optional[float] = None
    rejected_amount: Optional[float] = None
    letter_date: Optional[str] = None


class PolicyEvidence(BaseModel):
    kind: str
    clause_ref: Optional[str] = None
    page: Optional[int] = None
    verbatim: Optional[str] = None
    relevance: str
    match_notes: str


class CitedClauseMatch(BaseModel):
    kind: str
    clause_ref: Optional[str] = None
    page: Optional[int] = None
    verbatim: str


class CitedClauseStatus(BaseModel):
    clause_number: str
    found_in_policy: bool
    matched_items: list[CitedClauseMatch] = Field(default_factory=list)


class KnowledgeEvidence(BaseModel):
    topic: str
    source_id: str
    title: str
    authority: str
    doc_type: str
    knowledge_category: str = "regulatory"
    url: str
    pages: str
    section_label: Optional[str] = None
    text: str
    insurer: Optional[str] = None
    product_name: Optional[str] = None
    uin: Optional[str] = None
    publication_date: Optional[str] = None
    effective_date: Optional[str] = None
    version: Optional[str] = None
    document_status: Optional[str] = None
    vector_score: Optional[float] = None
    vector_rank: Optional[int] = None
    keyword_rank: Optional[int] = None
    rrf_score: float
    confidence: Literal["high", "medium", "low"]
    anchors_matched: list[str] = Field(default_factory=list)
    answers_topic: bool


class RegulatoryEvidence(KnowledgeEvidence):
    knowledge_category: Literal["regulatory"] = "regulatory"

    @model_validator(mode="after")
    def exclude_insurer_policy_documents(self) -> "RegulatoryEvidence":
        if self.doc_type in ("policy_wording", "cis", "ombudsman_award"):
            raise ValueError(
                "Insurer policy documents and Ombudsman awards cannot be regulatory evidence"
            )
        return self


class InsurerPolicyEvidence(KnowledgeEvidence):
    knowledge_category: Literal["insurer_policy"] = "insurer_policy"

    @model_validator(mode="after")
    def require_insurer_policy_document(self) -> "InsurerPolicyEvidence":
        if self.doc_type not in ("policy_wording", "cis"):
            raise ValueError("Insurer policy evidence requires policy_wording or cis doc_type")
        return self


class OmbudsmanDecisionEvidence(KnowledgeEvidence):
    knowledge_category: Literal["regulatory"] = "regulatory"

    @model_validator(mode="after")
    def require_ombudsman_award(self) -> "OmbudsmanDecisionEvidence":
        if self.doc_type != "ombudsman_award":
            raise ValueError("Ombudsman decision evidence requires ombudsman_award doc_type")
        return self


class NotFoundTopic(BaseModel):
    topic: str
    reason: str
    queries_tried: list[str] = Field(default_factory=list)


class QueryUsed(BaseModel):
    topic: str
    query: str


class KBSourceInfo(BaseModel):
    source_id: str
    title: str
    knowledge_category: str = "regulatory"
    insurer: Optional[str] = None
    product_name: Optional[str] = None
    uin: Optional[str] = None
    publication_date: Optional[str] = None
    effective_date: Optional[str] = None
    version: Optional[str] = None
    document_status: Optional[str] = None
    url: str


class KBInfo(BaseModel):
    embed_model: str
    last_updated: Optional[str] = None
    sources: list[KBSourceInfo] = Field(default_factory=list)


class EvidencePack(BaseModel):
    schema_version: Literal["1"] = "1"
    created_at: datetime
    case_id: str
    letter_summary: LetterSummary
    policy_evidence: list[PolicyEvidence] = Field(default_factory=list)
    insurer_policy_evidence: list[InsurerPolicyEvidence] = Field(default_factory=list)
    policy_kb_applicability_status: Literal[
        "matched", "requires_human_verification", "no_matching_policy"
    ] = "no_matching_policy"
    policy_kb_verification_reason: Optional[str] = None
    cited_clauses_status: list[CitedClauseStatus] = Field(default_factory=list)
    regulatory_evidence: list[RegulatoryEvidence] = Field(default_factory=list)
    ombudsman_decision_evidence: list[OmbudsmanDecisionEvidence] = Field(default_factory=list)
    topics_found: list[str] = Field(default_factory=list)
    not_found_topics: list[NotFoundTopic] = Field(default_factory=list)
    low_confidence_hits: list[RegulatoryEvidence] = Field(default_factory=list)
    computed_facts: dict[str, Any] = Field(default_factory=dict)
    queries_used: list[QueryUsed] = Field(default_factory=list)
    kb_info: KBInfo
    mode: Literal["hybrid", "keyword_only"]
    policy_missing: bool = False
    warnings: list[str] = Field(default_factory=list)
    needs_user_action: bool = False
    user_action_reason: Optional[str] = None
    disclaimer: str = (
        "Retrieved text from official documents is shown for assistance only. "
        "Verify rules and deadlines on the official sites. This is not legal advice."
    )


class EvidenceRequest(BaseModel):
    letter: LetterResult
    policy: Optional[PolicyResult] = None
    keyword_only: bool = False
