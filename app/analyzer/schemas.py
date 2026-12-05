"""Structured schemas for analyzer requests, drafts, and validated responses."""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.retriever.schemas import EvidencePack

AssessmentOutcome = Literal[
    "LIKELY_SUPPORTED",
    "POSSIBLY_UNSUPPORTED",
    "INSUFFICIENT_EVIDENCE",
    "CONFLICTING_EVIDENCE",
]
ConfidenceLevel = Literal["HIGH", "MEDIUM", "LOW"]
EvidenceType = Literal[
    "policy",
    "insurer_policy_kb",
    "irdai",
    "ombudsman",
    "regulatory",
    "letter",
    "computed_fact",
    "retrieval_status",
]


class AnalysisStatement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1)
    basis: Literal["direct_fact", "interpretation", "missing_or_unverified"]
    evidence_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def require_evidence_for_assertions(self) -> "AnalysisStatement":
        if self.basis != "missing_or_unverified" and not self.evidence_ids:
            raise ValueError("Fact and interpretation statements must cite evidence IDs")
        return self


class AssessmentDetails(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: AssessmentOutcome
    explanation: str = Field(min_length=1)
    evidence_ids: list[str] = Field(min_length=1)


class RejectionAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stated_reason: Optional[str] = None
    rejection_category: Optional[str] = None
    facts_relied_on: list[AnalysisStatement] = Field(default_factory=list)
    analysis: AnalysisStatement


class PolicyClauseReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clause_number: str
    found_in_policy: bool
    policy_wording: Optional[str] = None
    assessment: str = Field(min_length=1)
    evidence_ids: list[str] = Field(min_length=1)


class PolicyAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cited_clauses: list[PolicyClauseReview] = Field(default_factory=list)
    overall_analysis: AnalysisStatement
    mismatches: list[AnalysisStatement] = Field(default_factory=list)


class RegulatoryAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    relevant_provisions: list[AnalysisStatement] = Field(default_factory=list)
    supports_insurer_reasoning: list[AnalysisStatement] = Field(default_factory=list)
    raises_questions: list[AnalysisStatement] = Field(default_factory=list)
    evidence_not_found: list[AnalysisStatement] = Field(default_factory=list)
    overall_analysis: AnalysisStatement


class MissingInformation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    information: str = Field(min_length=1)
    why_it_could_change_assessment: str = Field(min_length=1)
    evidence_ids: list[str] = Field(min_length=1)


class TimelineAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    findings: list[AnalysisStatement] = Field(default_factory=list)
    missing_dates: list[MissingInformation] = Field(default_factory=list)
    coverage_history_caution: Optional[AnalysisStatement] = None


class PotentialIssue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    issue: str = Field(min_length=1)
    explanation: str = Field(min_length=1)
    evidence_ids: list[str] = Field(min_length=1)


class RecommendedNextStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    evidence_ids: list[str] = Field(min_length=1)


class EvidenceCitation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_id: str
    source_title: Optional[str] = None
    source_id: Optional[str] = None
    page: Optional[str] = None
    section_label: Optional[str] = None
    excerpt: str
    evidence_type: EvidenceType
    url: Optional[str] = None
    effective_date: Optional[str] = None
    knowledge_category: Optional[str] = None
    insurer: Optional[str] = None
    product_name: Optional[str] = None
    uin: Optional[str] = None
    publication_date: Optional[str] = None
    version: Optional[str] = None
    document_status: Optional[str] = None
    confidence: Optional[Literal["high", "medium", "low"]] = None
    is_synthetic: bool = False
    contains_instruction_like_text: bool = False


class ClaimAnalysisDraft(BaseModel):
    """Untrusted JSON shape returned by Gemini before citation resolution."""
    model_config = ConfigDict(extra="forbid")

    assessment: AssessmentDetails
    confidence: ConfidenceLevel
    executive_summary: AnalysisStatement
    rejection_analysis: RejectionAnalysis
    policy_analysis: PolicyAnalysis
    regulatory_analysis: RegulatoryAnalysis
    timeline_analysis: TimelineAnalysis
    supporting_evidence_ids: list[str] = Field(default_factory=list)
    contradicting_evidence_ids: list[str] = Field(default_factory=list)
    uncertain_evidence_ids: list[str] = Field(default_factory=list)
    missing_information: list[MissingInformation] = Field(default_factory=list)
    potential_issues: list[PotentialIssue] = Field(default_factory=list)
    recommended_next_steps: list[RecommendedNextStep] = Field(default_factory=list)
    questions_for_user: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    needs_human_review: bool


class ClaimAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1"] = "1"
    case_id: str
    analysis_status: Literal["completed"] = "completed"
    assessment: AssessmentDetails
    confidence: ConfidenceLevel
    executive_summary: AnalysisStatement
    rejection_analysis: RejectionAnalysis
    policy_analysis: PolicyAnalysis
    regulatory_analysis: RegulatoryAnalysis
    timeline_analysis: TimelineAnalysis
    supporting_evidence: list[EvidenceCitation] = Field(default_factory=list)
    contradicting_evidence: list[EvidenceCitation] = Field(default_factory=list)
    uncertain_evidence: list[EvidenceCitation] = Field(default_factory=list)
    missing_information: list[MissingInformation] = Field(default_factory=list)
    potential_issues: list[PotentialIssue] = Field(default_factory=list)
    recommended_next_steps: list[RecommendedNextStep] = Field(default_factory=list)
    questions_for_user: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    needs_human_review: bool
    disclaimer: str = (
        "This is a preliminary AI-assisted assessment, not a legal decision or legal advice. "
        "Verify cited material and consult a qualified professional when needed."
    )
    created_at: datetime


class AnalyzeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_pack: EvidencePack
