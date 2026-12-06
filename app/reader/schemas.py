"""
app/reader/schemas.py — Pydantic v2 models for the Document Reader module.

Field names match the LLM JSON schemas exactly.
No patient-identity fields (name, phone, address, email, diagnosis) exist.
"""
from __future__ import annotations

import re
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------

class DocumentType(str, Enum):
    insurer_rejection_letter = "INSURER_REJECTION_LETTER"
    health_insurance_policy = "HEALTH_INSURANCE_POLICY"
    customer_information_sheet = "CUSTOMER_INFORMATION_SHEET"
    other_document = "OTHER"
    rejection_letter = "rejection_letter"
    query_letter = "query_letter"
    partial_settlement = "partial_settlement"
    other = "other"


class MissingInformation(BaseModel):
    field: str
    reason: Literal[
        "required_for_workflow",
        "not_applicable",
        "not_in_source",
        "unreadable_or_uncertain",
    ]
    detail: str | None = None


class RejectionCategory(str, Enum):
    pre_existing_disease = "pre_existing_disease"
    waiting_period = "waiting_period"
    documents_missing = "documents_missing"
    non_disclosure = "non_disclosure"
    exclusion_clause = "exclusion_clause"
    not_medically_necessary = "not_medically_necessary"
    policy_lapsed = "policy_lapsed"
    sub_limit_exceeded = "sub_limit_exceeded"
    delay_in_intimation = "delay_in_intimation"
    network_issue = "network_issue"
    other = "other"
    unclear = "unclear"


# ---------------------------------------------------------------------------
# Shared helper
# ---------------------------------------------------------------------------

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _validate_date(value: str | None, field_name: str, unreadable: list[str]) -> str | None:
    """Return the date if it's valid ISO-8601, else None and append field_name."""
    if value is None:
        return None
    if not _ISO_DATE_RE.match(value):
        if field_name not in unreadable:
            unreadable.append(field_name)
        return None
    return value


# ---------------------------------------------------------------------------
# Policy sub-models
# ---------------------------------------------------------------------------

class WaitingPeriod(BaseModel):
    type: str
    duration: str
    clause_ref: str | None = None
    page: int | None = None
    verbatim: str


class Exclusion(BaseModel):
    title: str
    clause_ref: str | None = None
    page: int | None = None
    verbatim: str


class SubLimit(BaseModel):
    item: str
    limit: str
    clause_ref: str | None = None
    page: int | None = None
    verbatim: str


class CoPayment(BaseModel):
    item: str
    detail: str
    clause_ref: str | None = None
    page: int | None = None
    verbatim: str


class PagedText(BaseModel):
    verbatim: str | None = None
    page: int | None = None


# ---------------------------------------------------------------------------
# Result models
# ---------------------------------------------------------------------------

class LetterResult(BaseModel):
    document_type: DocumentType
    language: str
    insurer_name: str | None = None
    policy_number: str | None = None
    claim_number: str | None = None
    hospital_name: str | None = None
    admission_date: str | None = None
    discharge_date: str | None = None
    letter_date: str | None = None
    claimed_amount: float | None = Field(default=None, ge=0)
    claimed_amount_verbatim: str | None = None
    approved_amount: float | None = Field(default=None, ge=0)
    approved_amount_verbatim: str | None = None
    rejected_amount: float | None = Field(default=None, ge=0)
    rejected_amount_verbatim: str | None = None
    rejection_reason_verbatim: str | None = None
    rejection_category: RejectionCategory
    clauses_cited_by_insurer: list[str] = Field(default_factory=list)
    documents_requested: list[str] = Field(default_factory=list)
    appeal_or_grievance_info_mentioned: str | None = None
    deadline_mentioned_in_letter: str | None = None
    field_confidence: dict[str, Literal["high", "medium", "low"]] = Field(default_factory=dict)
    unreadable_or_missing: list[str] = Field(default_factory=list)
    missing_fields: list[MissingInformation] = Field(default_factory=list)
    # Action flags
    needs_user_action: bool = False
    user_action_reason: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _validate_dates(cls, values: dict) -> dict:
        if not isinstance(values, dict):
            values = values.model_dump()
        unreadable: list[str] = list(values.get("unreadable_or_missing") or [])
        for field_name in ("admission_date", "discharge_date", "letter_date"):
            values[field_name] = _validate_date(values.get(field_name), field_name, unreadable)
        values["unreadable_or_missing"] = unreadable
        return values


class HistoricalEvidenceReference(BaseModel):
    source: str
    page: int | None = None
    excerpt: str


class HistoricalAwardResult(BaseModel):
    document_type: Literal["INSURANCE_OMBUDSMAN_AWARD"]
    extraction_warning: str | None = None
    ombudsman_centre: str | None = None
    case_reference_number: str | None = None
    complainant: str | None = None
    insurer_name: str | None = None
    policy_type: str | None = None
    dispute_summary: str | None = None
    treatment_details: str | None = None
    treatment_date: str | None = None
    repudiation_reason: str | None = None
    award_quoted_clause: str | None = None
    award_clause_reference: str | None = None
    award_clause_page: int | None = None
    policy_uin_mentioned: str | None = None
    policy_version_mentioned: str | None = None
    ombudsman_findings: str | None = None
    final_decision: str | None = None
    award_date: str | None = None
    supporting_evidence: list[HistoricalEvidenceReference] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _validate_dates(cls, values: dict) -> dict:
        if not isinstance(values, dict):
            values = values.model_dump()
        for field_name in ("treatment_date", "award_date"):
            value = values.get(field_name)
            if value is not None and (
                not isinstance(value, str) or not _ISO_DATE_RE.match(value)
            ):
                values[field_name] = None
        return values


class PolicyResult(BaseModel):
    document_type: DocumentType = DocumentType.health_insurance_policy
    insurer_name: str | None = None
    product_name: str | None = None
    uin: str | None = None
    version_label: str | None = None
    version_year: int | None = Field(default=None, ge=1900, le=2200)
    version_effective_date: str | None = None
    version_end_date: str | None = None
    policy_number: str | None = None
    policy_start_date: str | None = None
    policy_end_date: str | None = None
    sum_insured: float | None = Field(default=None, ge=0)
    continuous_coverage_years: float | None = None
    waiting_periods: list[WaitingPeriod] = Field(default_factory=list)
    exclusions: list[Exclusion] = Field(default_factory=list)
    sub_limits: list[SubLimit] = Field(default_factory=list)
    co_payments: list[CoPayment] = Field(default_factory=list)
    claim_intimation_rules: PagedText = Field(default_factory=PagedText)
    grievance_process: PagedText = Field(default_factory=PagedText)
    unreadable_or_missing: list[str] = Field(default_factory=list)
    missing_fields: list[MissingInformation] = Field(default_factory=list)
    # Action flags
    needs_user_action: bool = False
    user_action_reason: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _validate_dates(cls, values: dict) -> dict:
        unreadable: list[str] = list(values.get("unreadable_or_missing") or [])
        for field_name in (
            "policy_start_date",
            "policy_end_date",
            "version_effective_date",
            "version_end_date",
        ):
            values[field_name] = _validate_date(values.get(field_name), field_name, unreadable)
        values["unreadable_or_missing"] = unreadable
        return values


# ---------------------------------------------------------------------------
# Error model
# ---------------------------------------------------------------------------

class ErrorResult(BaseModel):
    error: str
    needs_user_action: bool
