"""Validated API and state models for ClaimLadai investigations."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from app.analyzer.schemas import ClaimAnalysis
from app.appeal.schemas import GeneratedAppeal
from app.reader.schemas import HistoricalAwardResult, LetterResult, PolicyResult
from app.retriever.schemas import EvidencePack

InvestigationStatus = Literal[
    "running",
    "awaiting_user_input",
    "awaiting_human_review",
    "completed",
    "failed",
]


class AgentEvent(BaseModel):
    event_id: str
    investigation_id: str
    agent_name: str
    action: str
    decision: str
    reason: str
    status: Literal[
        "STARTED",
        "COMPLETED",
        "DECISION",
        "PAUSED",
        "FAILED",
        "WAITING_FOR_APPROVAL",
    ]
    timestamp: datetime
    metadata: dict[str, Any] = Field(default_factory=dict)


class InvestigationRecord(BaseModel):
    investigation_id: str
    status: InvestigationStatus = "running"
    current_agent: Optional[str] = None
    next_action: Optional[str] = None
    missing_information: list[str] = Field(default_factory=list)
    evidence_conflicts: list[str] = Field(default_factory=list)
    appeal_status: Literal["not_requested", "draft_ready", "failed"] = "not_requested"
    letter: Optional[LetterResult] = None
    historical_award: Optional[HistoricalAwardResult] = None
    policy: Optional[PolicyResult] = None
    policy_compatibility: Optional[Literal["verified_match", "unverified", "mismatch"]] = None
    policy_compatibility_warning: Optional[str] = None
    evidence_pack: Optional[EvidencePack] = None
    analysis: Optional[ClaimAnalysis] = None
    appeal: Optional[GeneratedAppeal] = None
    events: list[AgentEvent] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class InvestigationResponse(InvestigationRecord):
    """Public response intentionally excludes uploaded document bytes."""


class InvestigationEventsResponse(BaseModel):
    investigation_id: str
    events: list[AgentEvent]
