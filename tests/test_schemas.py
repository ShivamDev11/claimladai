"""
tests/test_schemas.py — Offline unit tests for Pydantic schemas.

LLM is never called; all tests are purely data-validation.
Run with: pytest tests/test_schemas.py
"""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.reader.schemas import (
    DocumentType,
    ErrorResult,
    LetterResult,
    PolicyResult,
    RejectionCategory,
    WaitingPeriod,
    Exclusion,
    SubLimit,
    CoPayment,
    PagedText,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _minimal_letter(**overrides) -> dict:
    base = {
        "document_type": "rejection_letter",
        "language": "English",
        "rejection_category": "pre_existing_disease",
        "clauses_cited_by_insurer": [],
        "documents_requested": [],
        "field_confidence": {},
        "unreadable_or_missing": [],
    }
    base.update(overrides)
    return base


def _minimal_policy(**overrides) -> dict:
    base = {
        "waiting_periods": [],
        "exclusions": [],
        "sub_limits": [],
        "co_payments": [],
        "claim_intimation_rules": {"verbatim": None, "page": None},
        "grievance_process": {"verbatim": None, "page": None},
        "unreadable_or_missing": [],
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# LetterResult — basic validation
# ---------------------------------------------------------------------------

class TestLetterResultValid:
    def test_minimal_letter(self):
        r = LetterResult.model_validate(_minimal_letter())
        assert r.document_type == DocumentType.rejection_letter
        assert r.rejection_category == RejectionCategory.pre_existing_disease
        assert r.needs_user_action is False
        assert r.user_action_reason is None

    def test_all_optional_fields_absent(self):
        r = LetterResult.model_validate(_minimal_letter())
        for field in (
            "insurer_name", "policy_number", "claim_number", "hospital_name",
            "admission_date", "discharge_date", "letter_date",
            "claimed_amount", "claimed_amount_verbatim",
            "approved_amount", "approved_amount_verbatim",
            "rejected_amount", "rejected_amount_verbatim",
            "rejection_reason_verbatim",
            "appeal_or_grievance_info_mentioned", "deadline_mentioned_in_letter",
        ):
            assert getattr(r, field) is None, f"{field} should default to None"

    def test_full_valid_letter(self):
        data = _minimal_letter(
            insurer_name="Star Health Insurance",
            policy_number="POL-2024-001",
            claim_number="CLM-2024-001",
            hospital_name="Apollo Hospital",
            admission_date="2024-01-15",
            discharge_date="2024-01-20",
            letter_date="2024-02-01",
            claimed_amount=150000.0,
            claimed_amount_verbatim="Rs. 1,50,000",
            rejected_amount=150000.0,
            rejected_amount_verbatim="Rs. 1,50,000 repudiated",
            rejection_reason_verbatim="Pre-existing condition not covered under policy clause 4.1.",
            rejection_category="pre_existing_disease",
            clauses_cited_by_insurer=["Clause 4.1", "Clause 7.3"],
            documents_requested=["Discharge summary", "Lab reports"],
            appeal_or_grievance_info_mentioned="Contact grievance officer within 30 days.",
            deadline_mentioned_in_letter="2024-03-01",
            field_confidence={"insurer_name": "high", "claim_number": "medium"},
            unreadable_or_missing=[],
        )
        r = LetterResult.model_validate(data)
        assert r.claimed_amount == 150000.0
        assert r.insurer_name == "Star Health Insurance"


class TestLetterResultDateValidation:
    def test_valid_iso_date_accepted(self):
        r = LetterResult.model_validate(_minimal_letter(admission_date="2024-06-15"))
        assert r.admission_date == "2024-06-15"

    def test_ambiguous_date_becomes_none(self):
        r = LetterResult.model_validate(_minimal_letter(admission_date="15/06/2024"))
        assert r.admission_date is None
        assert "admission_date" in r.unreadable_or_missing

    def test_non_iso_date_becomes_none_and_added_to_unreadable(self):
        r = LetterResult.model_validate(_minimal_letter(letter_date="March 5, 2024"))
        assert r.letter_date is None
        assert "letter_date" in r.unreadable_or_missing

    def test_all_three_dates_invalid(self):
        r = LetterResult.model_validate(_minimal_letter(
            admission_date="05/03/2024",
            discharge_date="06/03/2024",
            letter_date="07/03/2024",
        ))
        assert r.admission_date is None
        assert r.discharge_date is None
        assert r.letter_date is None
        assert set(["admission_date", "discharge_date", "letter_date"]).issubset(
            set(r.unreadable_or_missing)
        )

    def test_null_date_stays_null(self):
        r = LetterResult.model_validate(_minimal_letter(admission_date=None))
        assert r.admission_date is None
        assert "admission_date" not in r.unreadable_or_missing


class TestLetterResultEnumValidation:
    def test_unknown_rejection_category_raises(self):
        with pytest.raises(ValidationError):
            LetterResult.model_validate(_minimal_letter(rejection_category="fraud"))

    def test_all_valid_rejection_categories(self):
        cats = [
            "pre_existing_disease", "waiting_period", "documents_missing",
            "non_disclosure", "exclusion_clause", "not_medically_necessary",
            "policy_lapsed", "sub_limit_exceeded", "delay_in_intimation",
            "network_issue", "other", "unclear",
        ]
        for cat in cats:
            r = LetterResult.model_validate(_minimal_letter(rejection_category=cat))
            assert r.rejection_category.value == cat

    def test_unknown_document_type_raises(self):
        with pytest.raises(ValidationError):
            LetterResult.model_validate(_minimal_letter(document_type="invoice"))

    def test_all_valid_document_types(self):
        for dt in ("rejection_letter", "query_letter", "partial_settlement", "other"):
            r = LetterResult.model_validate(_minimal_letter(document_type=dt))
            assert r.document_type.value == dt


class TestLetterResultAmounts:
    def test_negative_claimed_amount_rejected(self):
        with pytest.raises(ValidationError):
            LetterResult.model_validate(_minimal_letter(claimed_amount=-100.0))

    def test_negative_rejected_amount_rejected(self):
        with pytest.raises(ValidationError):
            LetterResult.model_validate(_minimal_letter(rejected_amount=-1.0))

    def test_zero_amount_accepted(self):
        r = LetterResult.model_validate(_minimal_letter(claimed_amount=0.0))
        assert r.claimed_amount == 0.0


class TestLetterFieldConfidence:
    def test_valid_confidence_values(self):
        fc = {"insurer_name": "high", "claim_number": "medium", "hospital_name": "low"}
        r = LetterResult.model_validate(_minimal_letter(field_confidence=fc))
        assert r.field_confidence["insurer_name"] == "high"

    def test_invalid_confidence_value_raises(self):
        with pytest.raises(ValidationError):
            LetterResult.model_validate(_minimal_letter(field_confidence={"insurer_name": "very_high"}))


class TestNoPatientIdentityFields:
    """Ensure no patient-identity fields exist on either model."""

    _FORBIDDEN = {"name", "patient_name", "phone", "mobile", "address", "email", "diagnosis"}

    def test_letter_has_no_identity_fields(self):
        for field in self._FORBIDDEN:
            assert field not in LetterResult.model_fields, (
                f"LetterResult must not have field '{field}'"
            )

    def test_policy_has_no_identity_fields(self):
        for field in self._FORBIDDEN:
            assert field not in PolicyResult.model_fields, (
                f"PolicyResult must not have field '{field}'"
            )


# ---------------------------------------------------------------------------
# PolicyResult — basic validation
# ---------------------------------------------------------------------------

class TestPolicyResultValid:
    def test_minimal_policy(self):
        p = PolicyResult.model_validate(_minimal_policy())
        assert p.insurer_name is None
        assert p.waiting_periods == []
        assert p.exclusions == []
        assert p.sub_limits == []
        assert p.co_payments == []
        assert p.needs_user_action is False

    def test_full_valid_policy(self):
        data = _minimal_policy(
            insurer_name="HDFC ERGO",
            product_name="Optima Restore",
            policy_number="POL-2023-999",
            policy_start_date="2023-04-01",
            policy_end_date="2024-03-31",
            sum_insured=500000.0,
            continuous_coverage_years=3.0,
            waiting_periods=[
                {
                    "type": "initial waiting period",
                    "duration": "30 days",
                    "clause_ref": "Clause 3.1",
                    "page": 5,
                    "verbatim": "No claim shall be payable during the first 30 days.",
                }
            ],
            exclusions=[
                {
                    "title": "Cosmetic Surgery",
                    "clause_ref": "Clause 4.5",
                    "page": 8,
                    "verbatim": "Cosmetic or plastic surgery is excluded.",
                }
            ],
            sub_limits=[
                {
                    "item": "Room Rent",
                    "limit": "1% of sum insured per day",
                    "clause_ref": "Clause 4.1",
                    "page": 6,
                    "verbatim": "Room rent capped at 1% of sum insured per day.",
                }
            ],
            co_payments=[
                {
                    "item": "Senior Citizen",
                    "detail": "10% co-payment",
                    "clause_ref": "Clause 6.2",
                    "page": 7,
                    "verbatim": "Co-payment: 10% of the admissible claim amount for insured persons aged 60 years and above",
                }
            ],
            claim_intimation_rules={"verbatim": "Intimate within 24 hours.", "page": 10},
            grievance_process={"verbatim": "Lodge grievance at www.hdfcergo.com.", "page": 12},
        )
        p = PolicyResult.model_validate(data)
        assert p.sum_insured == 500000.0
        assert len(p.waiting_periods) == 1
        assert p.waiting_periods[0].type == "initial waiting period"
        assert len(p.co_payments) == 1
        assert p.co_payments[0].item == "Senior Citizen"
        assert p.sub_limits[0].clause_ref == "Clause 4.1"

    def test_policy_date_invalid_becomes_none(self):
        data = _minimal_policy(policy_start_date="01-04-2023")
        p = PolicyResult.model_validate(data)
        assert p.policy_start_date is None
        assert "policy_start_date" in p.unreadable_or_missing

    def test_negative_sum_insured_rejected(self):
        with pytest.raises(ValidationError):
            PolicyResult.model_validate(_minimal_policy(sum_insured=-1.0))

    def test_missing_optional_fields_default(self):
        p = PolicyResult.model_validate(_minimal_policy())
        assert p.claim_intimation_rules.verbatim is None
        assert p.grievance_process.verbatim is None


# ---------------------------------------------------------------------------
# ErrorResult
# ---------------------------------------------------------------------------

class TestErrorResult:
    def test_valid_error_result(self):
        e = ErrorResult(error="Something went wrong", needs_user_action=True)
        assert e.error == "Something went wrong"
        assert e.needs_user_action is True

    def test_needs_user_action_false(self):
        e = ErrorResult(error="Parse failed", needs_user_action=False)
        assert e.needs_user_action is False
