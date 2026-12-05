"""Pydantic schemas for Module 5 appeal generation."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.analyzer.schemas import ClaimAnalysis
from app.reader.schemas import LetterResult, PolicyResult
from app.retriever.schemas import EvidencePack


class AppealPoint(BaseModel):
    """Untrusted model-generated response point before rendering."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=1800)
    evidence_ids: list[str] = Field(min_length=1)


class AppealDraft(BaseModel):
    """Minimal model output; personal details and citations are rendered server-side."""

    model_config = ConfigDict(extra="forbid")

    response_points: list[AppealPoint] = Field(min_length=1, max_length=6)


class GeneratedAppeal(BaseModel):
    """Review-required appeal draft in structured and copyable formats."""

    model_config = ConfigDict(extra="forbid")

    recipient: str
    subject: str
    reference_details: list[str] = Field(default_factory=list)
    appeal_body: str
    supporting_documents: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    disclaimer: str
    human_review_required: Literal[True] = True
    plain_text_letter: str


class GenerateAppealRequest(BaseModel):
    """Validated Module 3/4 input with optional Module 1 source results."""

    model_config = ConfigDict(extra="forbid")

    evidence_pack: EvidencePack
    analysis: ClaimAnalysis
    letter: Optional[LetterResult] = None
    policy: Optional[PolicyResult] = None

    @model_validator(mode="after")
    def validate_case_and_source_consistency(self) -> "GenerateAppealRequest":
        if self.analysis.case_id != self.evidence_pack.case_id:
            raise ValueError("ClaimAnalysis and EvidencePack case IDs do not match")

        summary = self.evidence_pack.letter_summary
        sources = [
            ("insurer name", summary.insurer_name),
            ("policy number", summary.policy_number),
            ("claim number", summary.claim_number),
        ]
        if self.letter is not None:
            sources.extend([
                ("insurer name", self.letter.insurer_name),
                ("policy number", self.letter.policy_number),
                ("claim number", self.letter.claim_number),
            ])
        if self.policy is not None:
            sources.extend([
                ("insurer name", self.policy.insurer_name),
                ("policy number", self.policy.policy_number),
            ])

        for field_name in ("insurer name", "policy number", "claim number"):
            values = {
                value.strip().casefold()
                for label, value in sources
                if label == field_name and value and value.strip()
            }
            if len(values) > 1:
                raise ValueError(f"Conflicting {field_name} values in supplied sources")
        if self.letter and summary.rejection_reason_verbatim:
            letter_reason = (self.letter.rejection_reason_verbatim or "").strip()
            if letter_reason and letter_reason != summary.rejection_reason_verbatim.strip():
                raise ValueError("Conflicting rejection reasons in supplied sources")
        return self
