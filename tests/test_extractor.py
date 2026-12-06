"""
tests/test_extractor.py — Offline unit tests for the extractor module.

The LLM is fully mocked; no network calls are made.
Run with: pytest tests/test_extractor.py
"""
from __future__ import annotations

import io
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from app.reader.extractor import (
    LLMServiceError,
    _MEMORY_CACHE,
    _apply_letter_flags,
    _apply_policy_flags,
    _merge_policy_chunks,
    _strip_fences,
    extract_case_document,
    extract_letter,
    extract_policy,
    is_garbled_text,
)
from app.reader.pdf_utils import UploadValidationError, contains_non_latin, validate_upload
from app.reader.schemas import (
    ErrorResult,
    HistoricalAwardResult,
    LetterResult,
    PolicyResult,
    RejectionCategory,
)

# ---------------------------------------------------------------------------
# Synthetic test data helpers
# ---------------------------------------------------------------------------

VALID_LETTER_JSON = {
    "document_type": "rejection_letter",
    "language": "English",
    "insurer_name": "Star Health Insurance",
    "policy_number": "POL-001",
    "claim_number": "CLM-001",
    "hospital_name": "Apollo Hospital",
    "admission_date": "2024-01-10",
    "discharge_date": "2024-01-15",
    "letter_date": "2024-02-01",
    "claimed_amount": 100000.0,
    "claimed_amount_verbatim": "Claimed Rs. 1,00,000",
    "rejected_amount": 100000.0,
    "rejected_amount_verbatim": "Repudiated Rs. 1,00,000",
    "rejection_reason_verbatim": "Claim denied due to pre-existing condition per clause 4.1.",
    "rejection_category": "pre_existing_disease",
    "clauses_cited_by_insurer": ["Clause 4.1"],
    "documents_requested": [],
    "appeal_or_grievance_info_mentioned": None,
    "deadline_mentioned_in_letter": None,
    "field_confidence": {"insurer_name": "high", "claim_number": "high"},
    "unreadable_or_missing": [],
}

VALID_POLICY_JSON = {
    "insurer_name": "HDFC ERGO",
    "product_name": "Optima Restore",
    "policy_number": "POL-999",
    "policy_start_date": "2024-04-01",
    "policy_end_date": "2025-03-31",
    "sum_insured": 500000.0,
    "continuous_coverage_years": 2.0,
    "waiting_periods": [
        {
            "type": "initial",
            "duration": "30 days",
            "clause_ref": "3.1",
            "page": 5,
            "verbatim": "No claim payable in first 30 days.",
        }
    ],
    "exclusions": [
        {
            "title": "Cosmetic Surgery",
            "clause_ref": "4.5",
            "page": 8,
            "verbatim": "Cosmetic procedures are excluded.",
        }
    ],
    "sub_limits": [
        {
            "item": "Room Rent",
            "limit": "1% per day",
            "clause_ref": "Clause 4.1",
            "page": 6,
            "verbatim": "Room rent capped at 1% per day.",
        }
    ],
    "co_payments": [
        {
            "item": "Senior Citizen",
            "detail": "10% co-payment",
            "clause_ref": "Clause 6.2",
            "page": 7,
            "verbatim": "Co-payment: 10% of the admissible claim amount for insured persons aged 60 years and above",
        }
    ],
    "claim_intimation_rules": {"verbatim": "Intimate within 24h.", "page": 10},
    "grievance_process": {"verbatim": "Contact grievance@hdfc.com.", "page": 12},
    "unreadable_or_missing": [],
}

# A minimal valid PNG (1x1 white pixel)
_MINIMAL_PNG = (
    b"\x89PNG\r\n\x1a\n"
    + b"\x00\x00\x00\rIHDR"
    + b"\x00\x00\x00\x01"
    + b"\x00\x00\x00\x01"
    + b"\x08\x02"
    + b"\x00\x00\x00"
    + b"\x90wS\xde"
    + b"\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N"
    + b"\x00\x00\x00\x00IEND\xaeB`\x82"
)

# A minimal valid JPEG
_MINIMAL_JPEG = bytes([
    0xFF, 0xD8, 0xFF, 0xE0, 0x00, 0x10, 0x4A, 0x46, 0x49, 0x46, 0x00, 0x01,
    0x01, 0x00, 0x00, 0x01, 0x00, 0x01, 0x00, 0x00, 0xFF, 0xDB, 0x00, 0x43,
    0x00, 0x08, 0x06, 0x06, 0x07, 0x06, 0x05, 0x08, 0x07, 0x07, 0x07, 0x09,
    0x09, 0x08, 0x0A, 0x0C, 0x14, 0x0D, 0x0C, 0x0B, 0x0B, 0x0C, 0x19, 0x12,
    0x13, 0x0F, 0x14, 0x1D, 0x1A, 0x1F, 0x1E, 0x1D, 0x1A, 0x1C, 0x1C, 0x20,
    0x24, 0x2E, 0x27, 0x20, 0x22, 0x2C, 0x23, 0x1C, 0x1C, 0x28, 0x37, 0x29,
    0x2C, 0x30, 0x31, 0x34, 0x34, 0x34, 0x1F, 0x27, 0x39, 0x3D, 0x38, 0x32,
    0x3C, 0x2E, 0x33, 0x34, 0x32, 0xFF, 0xC0, 0x00, 0x0B, 0x08, 0x00, 0x01,
    0x00, 0x01, 0x01, 0x01, 0x11, 0x00, 0xFF, 0xC4, 0x00, 0x1F, 0x00, 0x00,
    0x01, 0x05, 0x01, 0x01, 0x01, 0x01, 0x01, 0x01, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08,
    0x09, 0x0A, 0x0B, 0xFF, 0xC4, 0x00, 0xB5, 0x10, 0x00, 0x02, 0x01, 0x03,
    0x03, 0x02, 0x04, 0x03, 0x05, 0x05, 0x04, 0x04, 0x00, 0x00, 0x01, 0x7D,
    0xDA, 0x00, 0x03, 0x01, 0x00, 0x02, 0x11, 0x03, 0x11, 0x00, 0xFF, 0xD9,
])


def _make_pdf_with_text(text: str) -> bytes:
    """Create a minimal single-page PDF with a text layer using PyMuPDF."""
    import os
    import fitz
    doc = fitz.open()
    page = doc.new_page()

    # If text contains non-ASCII characters, use a system font that supports unicode
    font_candidates = [
        "C:/Windows/Fonts/Nirmala.ttf",
        "C:/Windows/Fonts/mangal.ttf",
        "C:/Windows/Fonts/arialuni.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    ]
    font_path = next((f for f in font_candidates if os.path.exists(f)), None)

    if font_path and any(ord(c) > 127 for c in text):
        page.insert_font(fontname="unifont", fontfile=font_path)
        page.insert_text((50, 100), text, fontname="unifont")
    else:
        page.insert_text((50, 100), text)

    buf = io.BytesIO()
    doc.save(buf)
    doc.close()
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Utility function tests
# ---------------------------------------------------------------------------

class TestStripFences:
    def test_plain_json_unchanged(self):
        s = '{"a": 1}'
        assert _strip_fences(s) == s

    def test_json_fence_stripped(self):
        s = '```json\n{"a": 1}\n```'
        assert _strip_fences(s) == '{"a": 1}'

    def test_plain_fence_stripped(self):
        s = '```\n{"a": 1}\n```'
        assert _strip_fences(s) == '{"a": 1}'

    def test_fence_with_trailing_whitespace(self):
        s = '```json\n{"a": 1}\n```  '
        assert _strip_fences(s) == '{"a": 1}'


class TestValidateUpload:
    def test_valid_png(self):
        ext = validate_upload(_MINIMAL_PNG, "letter.png")
        assert ext == "png"

    def test_valid_jpg(self):
        ext = validate_upload(_MINIMAL_JPEG, "letter.jpg")
        assert ext == "jpg"

    def test_unsupported_extension_raises(self):
        with pytest.raises(UploadValidationError, match="Unsupported file type"):
            validate_upload(b"some content", "letter.docx")

    def test_no_extension_raises(self):
        with pytest.raises(UploadValidationError, match="Unsupported file type"):
            validate_upload(b"some content", "noextension")

    def test_oversized_file_raises(self):
        big = b"x" * (10 * 1024 * 1024 + 1)
        with pytest.raises(UploadValidationError, match="10 MB"):
            validate_upload(big, "big.pdf")

    def test_magic_mismatch_raises(self):
        with pytest.raises(UploadValidationError, match="magic bytes"):
            validate_upload(_MINIMAL_JPEG, "letter.png")


# ---------------------------------------------------------------------------
# Post-processing flag tests (no LLM needed)
# ---------------------------------------------------------------------------

class TestApplyLetterFlags:
    def _letter(self, **kwargs) -> LetterResult:
        base = {
            "document_type": "rejection_letter",
            "language": "English",
            "rejection_category": "pre_existing_disease",
            "clauses_cited_by_insurer": [],
            "documents_requested": [],
            "field_confidence": {},
            "unreadable_or_missing": [],
        }
        base.update(kwargs)
        return LetterResult.model_validate(base)

    def test_unclear_category_high_confidence_sets_insurer_reason(self):
        letter = self._letter(rejection_category="unclear", field_confidence={"insurer_name": "high"})
        result = _apply_letter_flags(letter)
        assert result.needs_user_action is True
        assert result.user_action_reason == "The letter does not clearly state a reason. Ask the insurer for the reason in writing."

    def test_unclear_category_low_confidence_sets_clearer_image_reason(self):
        fc = {f"field_{i}": "low" for i in range(4)}
        letter = self._letter(rejection_category="unclear", field_confidence=fc)
        result = _apply_letter_flags(letter)
        assert result.needs_user_action is True
        assert result.user_action_reason == "Photo is unclear, please upload a clearer image."

    def test_more_than_3_low_confidences_sets_flag(self):
        fc = {f"field_{i}": "low" for i in range(4)}
        letter = self._letter(field_confidence=fc)
        result = _apply_letter_flags(letter)
        assert result.needs_user_action is True

    def test_exactly_3_low_does_not_set_flag(self):
        fc = {f"field_{i}": "low" for i in range(3)}
        letter = self._letter(field_confidence=fc)
        result = _apply_letter_flags(letter)
        assert result.needs_user_action is False

    def test_clear_category_high_confidence_no_flag(self):
        fc = {"insurer_name": "high", "claim_number": "high"}
        letter = self._letter(field_confidence=fc)
        result = _apply_letter_flags(letter)
        assert result.needs_user_action is False

    def test_garble_replacement_char_sets_needs_user_action(self):
        letter = self._letter(rejection_reason_verbatim="दावा \ufffd अस्वीकृत कर दिया गया है")
        result = _apply_letter_flags(letter)
        assert result.needs_user_action is True
        assert result.user_action_reason == "Text could not be read reliably, please upload a clearer file or photo."

    def test_garble_isolated_devanagari_combining_marks_sets_needs_user_action(self):
        # Isolated matras with whitespace or non-Devanagari preceding: e.g. "ि ा "
        letter = self._letter(rejection_reason_verbatim=" \u093e \u093f ")
        result = _apply_letter_flags(letter)
        assert result.needs_user_action is True
        assert result.user_action_reason == "Text could not be read reliably, please upload a clearer file or photo."

    def test_amount_without_verbatim_is_nulled(self):
        letter = self._letter(
            claimed_amount=50000.0,
            claimed_amount_verbatim=None,
            approved_amount=20000.0,
            approved_amount_verbatim="",
            rejected_amount=30000.0,
            rejected_amount_verbatim="   ",
        )
        result = _apply_letter_flags(letter)
        assert result.claimed_amount is None
        assert result.approved_amount is None
        assert result.rejected_amount is None
        assert "claimed_amount" in result.unreadable_or_missing
        assert "approved_amount" in result.unreadable_or_missing
        assert "rejected_amount" in result.unreadable_or_missing

    def test_approved_amount_with_verbatim_is_kept(self):
        letter = self._letter(
            approved_amount=25000.0,
            approved_amount_verbatim="Approved Rs. 25,000",
        )
        result = _apply_letter_flags(letter)
        assert result.approved_amount == 25000.0
        assert "approved_amount" not in result.unreadable_or_missing

    def test_rejected_equal_to_claimed_without_distinct_verbatim_is_nulled(self):
        letter = self._letter(
            claimed_amount=100000.0,
            claimed_amount_verbatim="Rs. 1,00,000",
            rejected_amount=100000.0,
            rejected_amount_verbatim="Rs. 1,00,000",  # copied/identical verbatim
        )
        result = _apply_letter_flags(letter)
        assert result.claimed_amount == 100000.0
        assert result.rejected_amount is None
        assert "rejected_amount" in result.unreadable_or_missing

    def test_letter_genuinely_stating_both_amounts_keeps_both(self):
        letter = self._letter(
            claimed_amount=150000.0,
            claimed_amount_verbatim="Claimed sum: Rs. 1,50,000",
            rejected_amount=150000.0,
            rejected_amount_verbatim="Amount rejected: Rs. 1,50,000",  # distinct snippet
        )
        result = _apply_letter_flags(letter)
        assert result.claimed_amount == 150000.0
        assert result.rejected_amount == 150000.0
        assert "rejected_amount" not in result.unreadable_or_missing

    def test_medium_confidence_on_amount_or_date_appends_to_unreadable(self):
        letter = self._letter(
            admission_date="2024-01-10",
            claimed_amount=25000.0,
            claimed_amount_verbatim="Rs. 25,000",
            approved_amount=15000.0,
            approved_amount_verbatim="Rs. 15,000",
            field_confidence={
                "admission_date": "medium",
                "claimed_amount": "medium",
                "approved_amount": "medium",
                "insurer_name": "medium",  # non-date, non-amount field
            },
        )
        result = _apply_letter_flags(letter)
        assert "admission_date" in result.unreadable_or_missing
        assert "claimed_amount" in result.unreadable_or_missing
        assert "approved_amount" in result.unreadable_or_missing
        assert "insurer_name" not in result.unreadable_or_missing


class TestApplyPolicyFlags:
    def _policy(self, **kwargs) -> PolicyResult:
        base = {
            "waiting_periods": [],
            "exclusions": [],
            "sub_limits": [],
            "co_payments": [],
            "unreadable_or_missing": [],
        }
        base.update(kwargs)
        return PolicyResult.model_validate(base)

    def test_all_empty_lists_sets_flag(self):
        p = self._policy()
        result = _apply_policy_flags(p)
        assert result.needs_user_action is True

    def test_has_waiting_periods_no_flag(self):
        p = self._policy(waiting_periods=[
            {"type": "initial", "duration": "30 days", "verbatim": "30 days waiting."}
        ])
        result = _apply_policy_flags(p)
        assert result.needs_user_action is False

    def test_has_exclusions_no_flag(self):
        p = self._policy(exclusions=[
            {"title": "Cosmetic", "verbatim": "Cosmetic excluded."}
        ])
        result = _apply_policy_flags(p)
        assert result.needs_user_action is False

    def test_has_co_payments_no_flag(self):
        p = self._policy(co_payments=[
            {"item": "Co-pay", "detail": "10%", "clause_ref": "4.2", "page": 5, "verbatim": "10% co-pay."}
        ])
        result = _apply_policy_flags(p)
        assert result.needs_user_action is False


# ---------------------------------------------------------------------------
# Chunk merge deduplication test
# ---------------------------------------------------------------------------

class TestMergePolicyChunks:
    def _chunk(self, wp=None, ex=None, sl=None, cp=None, insurer=None) -> PolicyResult:
        return PolicyResult.model_validate({
            "insurer_name": insurer,
            "waiting_periods": wp or [],
            "exclusions": ex or [],
            "sub_limits": sl or [],
            "co_payments": cp or [],
            "unreadable_or_missing": [],
        })

    def test_deduplicates_waiting_periods(self):
        verbatim = "No claim payable in first 30 days."
        wp = [{"type": "initial", "duration": "30 days", "verbatim": verbatim}]
        c1 = self._chunk(wp=wp)
        c2 = self._chunk(wp=wp)
        merged = _merge_policy_chunks([c1, c2], total_pages=10, max_pages=40)
        assert len(merged.waiting_periods) == 1

    def test_deduplicates_exclusions(self):
        verbatim = "Cosmetic procedures are excluded."
        ex = [{"title": "Cosmetic", "verbatim": verbatim}]
        c1 = self._chunk(ex=ex)
        c2 = self._chunk(ex=ex)
        merged = _merge_policy_chunks([c1, c2], total_pages=10, max_pages=40)
        assert len(merged.exclusions) == 1

    def test_deduplicates_sub_limits(self):
        verbatim = "Room rent capped at 1% per day."
        sl = [{"item": "Room Rent", "limit": "1%", "verbatim": verbatim}]
        c1 = self._chunk(sl=sl)
        c2 = self._chunk(sl=sl)
        merged = _merge_policy_chunks([c1, c2], total_pages=10, max_pages=40)
        assert len(merged.sub_limits) == 1

    def test_deduplicates_co_payments(self):
        verbatim = "Co-payment: 10% of admissible claim."
        cp = [{"item": "Senior Citizen", "detail": "10%", "clause_ref": "6.2", "page": 7, "verbatim": verbatim}]
        c1 = self._chunk(cp=cp)
        c2 = self._chunk(cp=cp)
        merged = _merge_policy_chunks([c1, c2], total_pages=10, max_pages=40)
        assert len(merged.co_payments) == 1

    def test_keeps_distinct_items(self):
        c1 = self._chunk(ex=[{"title": "Cosmetic", "verbatim": "Cosmetic excluded."}])
        c2 = self._chunk(ex=[{"title": "Dental", "verbatim": "Dental excluded."}])
        merged = _merge_policy_chunks([c1, c2], total_pages=10, max_pages=40)
        assert len(merged.exclusions) == 2

    def test_first_non_null_scalar_wins(self):
        c1 = self._chunk(insurer="Star Health")
        c2 = self._chunk(insurer="HDFC ERGO")
        merged = _merge_policy_chunks([c1, c2], total_pages=10, max_pages=40)
        assert merged.insurer_name == "Star Health"

    def test_merges_unreadable_or_missing(self):
        c1 = PolicyResult.model_validate({
            "unreadable_or_missing": ["policy_start_date"],
            "waiting_periods": [], "exclusions": [], "sub_limits": [],
        })
        c2 = PolicyResult.model_validate({
            "unreadable_or_missing": ["policy_end_date"],
            "waiting_periods": [], "exclusions": [], "sub_limits": [],
        })
        merged = _merge_policy_chunks([c1, c2], total_pages=10, max_pages=40)
        assert "policy_start_date" in merged.unreadable_or_missing
        assert "policy_end_date" in merged.unreadable_or_missing


MOCK_LLM_PATH = "app.reader.extractor._call_llm"


class TestExtractLetterMocked:
    @pytest.fixture(autouse=True)
    def isolate_cache(self):
        from app.reader import extractor
        extractor._MEMORY_CACHE.clear()
        yield
        extractor._MEMORY_CACHE.clear()

    def test_valid_json_returns_letter_result(self):
        with patch(MOCK_LLM_PATH, return_value=json.dumps(VALID_LETTER_JSON)):
            result = extract_letter(_MINIMAL_PNG, "letter.png")
        assert isinstance(result, LetterResult)
        assert result.insurer_name == "Star Health Insurance"

    def test_case_document_reader_accepts_standard_rejection_letter(self):
        data = {**VALID_LETTER_JSON, "document_type": "INSURER_REJECTION_LETTER"}
        with patch(MOCK_LLM_PATH, return_value=json.dumps(data)):
            result = extract_case_document(_MINIMAL_PNG, "letter.png")
        assert isinstance(result, LetterResult)
        assert result.document_type.value == "INSURER_REJECTION_LETTER"

    def test_case_document_reader_extracts_ombudsman_award_from_content(self):
        award = {
            "document_type": "INSURANCE_OMBUDSMAN_AWARD",
            "ombudsman_centre": "Synthetic centre",
            "case_reference_number": "SYN-REF-01",
            "complainant": "Synthetic complainant",
            "insurer_name": "Synthetic insurer",
            "policy_type": "Health insurance",
            "dispute_summary": "Synthetic dispute",
            "treatment_details": "Synthetic treatment details",
            "repudiation_reason": "Synthetic repudiation reason",
            "award_quoted_clause": "Synthetic clause quoted in award",
            "ombudsman_findings": "Synthetic findings",
            "final_decision": "Synthetic decision",
            "award_date": "2011-06-01",
            "supporting_evidence": [{
                "source": "Synthetic award",
                "page": 5,
                "excerpt": "Synthetic source excerpt",
            }],
        }
        with patch(MOCK_LLM_PATH, return_value=json.dumps(award)):
            result = extract_case_document(_MINIMAL_PNG, "misleading-rejection-name.png")

        assert isinstance(result, HistoricalAwardResult)
        assert result.case_reference_number == "SYN-REF-01"
        assert result.award_quoted_clause == "Synthetic clause quoted in award"
        assert result.supporting_evidence[0].page == 5

    def test_case_document_reader_rejects_ombudsman_award_type(self):
        with patch(MOCK_LLM_PATH, return_value='{"document_type": "OTHER"}'):
            result = extract_case_document(_MINIMAL_PNG, "letter.png")
        assert isinstance(result, ErrorResult)
        assert result.error.startswith("Unsupported document type.")

    def test_fenced_json_is_accepted(self):
        fenced = "```json\n" + json.dumps(VALID_LETTER_JSON) + "\n```"
        with patch(MOCK_LLM_PATH, return_value=fenced):
            result = extract_letter(_MINIMAL_PNG, "letter.png")
        assert isinstance(result, LetterResult)

    def test_invalid_json_then_valid_on_retry(self):
        call_count = 0

        def _mock(system_prompt, parts):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return "not valid json {"
            return json.dumps(VALID_LETTER_JSON)

        with patch(MOCK_LLM_PATH, side_effect=_mock):
            result = extract_letter(_MINIMAL_PNG, "letter.png")
        assert isinstance(result, LetterResult)
        assert call_count == 2

    def test_invalid_twice_returns_error_model(self):
        with patch(MOCK_LLM_PATH, return_value="not valid json {{{"):
            result = extract_letter(_MINIMAL_PNG, "letter.png")
        assert isinstance(result, ErrorResult)
        assert result.needs_user_action is True

    def test_unclear_category_sets_needs_user_action(self):
        data = {**VALID_LETTER_JSON, "rejection_category": "unclear"}
        with patch(MOCK_LLM_PATH, return_value=json.dumps(data)):
            result = extract_letter(_MINIMAL_PNG, "letter.png")
        assert isinstance(result, LetterResult)
        assert result.needs_user_action is True

    def test_more_than_3_low_confidences_sets_needs_user_action(self):
        fc = {f"field_{i}": "low" for i in range(5)}
        data = {**VALID_LETTER_JSON, "field_confidence": fc}
        with patch(MOCK_LLM_PATH, return_value=json.dumps(data)):
            result = extract_letter(_MINIMAL_PNG, "letter.png")
        assert isinstance(result, LetterResult)
        assert result.needs_user_action is True

    def test_unsupported_file_type_raises(self):
        with pytest.raises(UploadValidationError, match="Unsupported"):
            extract_letter(b"content", "letter.docx")

    def test_oversized_file_raises(self):
        big = b"\x89PNG" + b"x" * (10 * 1024 * 1024)
        with pytest.raises(UploadValidationError, match="10 MB"):
            extract_letter(big, "big.png")

    def test_llm_service_error_returns_error_model(self):
        def _raise(*args, **kwargs):
            raise LLMServiceError("APIError", 503)

        with patch(MOCK_LLM_PATH, side_effect=_raise):
            result = extract_letter(_MINIMAL_PNG, "letter.png")
        assert isinstance(result, ErrorResult)
        assert "Gemini is temporarily unavailable, please try again in a minute." in result.error
        assert result.needs_user_action is True

    def test_generic_llm_service_error_returns_error_model(self):
        def _raise(*args, **kwargs):
            raise LLMServiceError("APIError", 400)

        with patch(MOCK_LLM_PATH, side_effect=_raise):
            result = extract_letter(_MINIMAL_PNG, "letter.png")
        assert isinstance(result, ErrorResult)
        assert "LLM provider error: APIError (HTTP 400)" in result.error
        assert result.needs_user_action is True

    def test_pdf_over_max_pages_sets_incomplete_warning(self):
        """A PDF with more pages than max_pages should set needs_user_action."""
        pdf_bytes = _make_pdf_with_text("Test rejection letter content.")
        from app.reader import extractor
        original_max = extractor.settings.max_pages
        extractor.settings.max_pages = 0  # Force truncated=True for any PDF

        try:
            with patch(MOCK_LLM_PATH, return_value=json.dumps(VALID_LETTER_JSON)):
                result = extract_letter(pdf_bytes, "letter.pdf")
            assert isinstance(result, LetterResult)
            assert result.needs_user_action is True
            assert "were read" in (result.user_action_reason or "")
        finally:
            extractor.settings.max_pages = original_max

    def test_text_layer_pdf_goes_through_text_path(self):
        """A PDF with sufficient text should use the text path, not rasterise."""
        long_text = "This is a rejection letter. " * 10  # > 50 chars
        pdf_bytes = _make_pdf_with_text(long_text)

        captured_parts = []

        def _capture_llm(system_prompt, parts):
            captured_parts.extend(parts)
            return json.dumps(VALID_LETTER_JSON)

        with patch(MOCK_LLM_PATH, side_effect=_capture_llm):
            result = extract_letter(pdf_bytes, "letter.pdf")

        assert isinstance(result, LetterResult)
        # At least one part should have .text containing "PAGE"
        from google.genai import types as genai_types
        has_text_part = any(
            hasattr(p, "text") and p.text and "PAGE" in p.text
            for p in captured_parts
        )
        assert has_text_part, "Expected at least one text part from text-layer PDF"

    def test_devanagari_pdf_goes_through_image_path(self):
        """A PDF with Devanagari text must ignore text layer and rasterise to image."""
        devanagari_text = "दावा अस्वीकृत पत्र. यह दस्तावेज़ बीमा अस्वीकृति के संबंध में है।"
        pdf_bytes = _make_pdf_with_text(devanagari_text)

        captured_parts = []

        def _capture_llm(system_prompt, parts):
            captured_parts.extend(parts)
            return json.dumps(VALID_LETTER_JSON)

        with patch(MOCK_LLM_PATH, side_effect=_capture_llm):
            result = extract_letter(pdf_bytes, "letter.pdf")

        assert isinstance(result, LetterResult)
        # Verify an image part was sent (types.Part with inline_data / mime_type image/jpeg)
        has_image_part = any(
            hasattr(p, "inline_data") and getattr(p.inline_data, "mime_type", "") in ("image/jpeg", "image/png")
            for p in captured_parts
        )
        assert has_image_part, "Expected Devanagari page to be rasterised as image"

    def test_contains_non_latin_detection(self):
        assert contains_non_latin("Hello world 123") is False
        assert contains_non_latin("Claim rejected under clause 4.1.") is False
        assert contains_non_latin("दावा") is True
        assert contains_non_latin("Policy अस्वीकृत") is True


# ---------------------------------------------------------------------------
# extract_policy — LLM mocked
# ---------------------------------------------------------------------------

class TestExtractPolicyMocked:
    @pytest.fixture(autouse=True)
    def isolate_cache(self):
        from app.reader import extractor
        extractor._MEMORY_CACHE.clear()
        yield
        extractor._MEMORY_CACHE.clear()

    def test_valid_json_returns_policy_result(self):
        with patch(MOCK_LLM_PATH, return_value=json.dumps(VALID_POLICY_JSON)):
            result = extract_policy(_MINIMAL_PNG, "policy.png")
        assert isinstance(result, PolicyResult)
        assert result.insurer_name == "HDFC ERGO"

    def test_policy_reader_rejects_unsupported_document_type(self):
        with patch(MOCK_LLM_PATH, return_value='{"document_type": "OTHER"}'):
            result = extract_policy(_MINIMAL_PNG, "policy.png")
        assert isinstance(result, ErrorResult)
        assert result.error.startswith("Unsupported document type.")

    def test_fenced_json_is_accepted(self):
        fenced = "```json\n" + json.dumps(VALID_POLICY_JSON) + "\n```"
        with patch(MOCK_LLM_PATH, return_value=fenced):
            result = extract_policy(_MINIMAL_PNG, "policy.png")
        assert isinstance(result, PolicyResult)

    def test_invalid_json_then_valid_on_retry(self):
        call_count = 0

        def _mock(system_prompt, parts):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return "not valid json {"
            return json.dumps(VALID_POLICY_JSON)

        with patch(MOCK_LLM_PATH, side_effect=_mock):
            result = extract_policy(_MINIMAL_PNG, "policy.png")
        assert isinstance(result, PolicyResult)
        assert call_count == 2

    def test_invalid_twice_returns_error_model(self):
        with patch(MOCK_LLM_PATH, return_value="bad json {{{"):
            result = extract_policy(_MINIMAL_PNG, "policy.png")
        assert isinstance(result, ErrorResult)

    def test_unsupported_file_type_raises(self):
        with pytest.raises(UploadValidationError):
            extract_policy(b"content", "policy.gif")

    def test_empty_policy_sets_needs_user_action(self):
        empty = {
            "insurer_name": None,
            "product_name": None,
            "policy_number": None,
            "policy_start_date": None,
            "policy_end_date": None,
            "sum_insured": None,
            "continuous_coverage_years": None,
            "waiting_periods": [],
            "exclusions": [],
            "sub_limits": [],
            "claim_intimation_rules": {"verbatim": None, "page": None},
            "grievance_process": {"verbatim": None, "page": None},
            "unreadable_or_missing": [],
        }
        with patch(MOCK_LLM_PATH, return_value=json.dumps(empty)):
            result = extract_policy(_MINIMAL_PNG, "policy.png")
        assert isinstance(result, PolicyResult)
        assert result.needs_user_action is True

    def test_pdf_chunked_and_merged(self):
        """Policy PDFs > 5 pages should be chunked; chunks merged."""
        import fitz
        doc = fitz.open()
        for i in range(7):
            page = doc.new_page()
            page.insert_text((50, 100), f"Policy page {i + 1} content. " * 5)
        buf = io.BytesIO()
        doc.save(buf)
        doc.close()
        pdf_bytes = buf.getvalue()

        call_count = 0

        def _chunk_mock(system_prompt, parts):
            nonlocal call_count
            call_count += 1
            data = {**VALID_POLICY_JSON, "insurer_name": f"Insurer {call_count}"}
            return json.dumps(data)

        with patch(MOCK_LLM_PATH, side_effect=_chunk_mock):
            result = extract_policy(pdf_bytes, "policy.pdf")

        assert isinstance(result, PolicyResult)
        assert call_count >= 2
        assert result.insurer_name == "Insurer 1"


# ---------------------------------------------------------------------------
# Caching, Fake LLM, and 429 Error Tests
# ---------------------------------------------------------------------------

class TestOptimizationAndCache:
    @pytest.fixture(autouse=True)
    def isolate_cache(self):
        from app.reader import extractor
        extractor._MEMORY_CACHE.clear()
        yield
        extractor._MEMORY_CACHE.clear()

    def test_cache_hit_avoids_llm_call_without_writing_to_disk(self, monkeypatch, tmp_path):
        monkeypatch.chdir(tmp_path)
        mock_data = json.dumps(VALID_LETTER_JSON)
        call_count = 0

        def _mock_llm(system_prompt, parts):
            nonlocal call_count
            call_count += 1
            return mock_data

        test_file = _MINIMAL_PNG + b"unique_cache_test"
        with patch(MOCK_LLM_PATH, side_effect=_mock_llm):
            # First call: populates cache
            res1 = extract_letter(test_file, "letter.png")
            assert call_count == 1
            assert isinstance(res1, LetterResult)
            assert not (tmp_path / ".cache").exists()

            # Second call: hits cache without calling LLM
            res2 = extract_letter(test_file, "letter.png")
            assert call_count == 1
            assert isinstance(res2, LetterResult)
            assert res2.insurer_name == res1.insurer_name

    def test_use_fake_llm_letter(self):
        from app.reader import extractor
        original_fake = extractor.settings.use_fake_llm
        extractor.settings.use_fake_llm = True
        try:
            with patch(MOCK_LLM_PATH) as mock_llm:
                result = extract_letter(_MINIMAL_PNG + b"fake1", "letter.png")
                assert mock_llm.call_count == 0
                assert isinstance(result, LetterResult)
                assert result.document_type.value == "rejection_letter"
        finally:
            extractor.settings.use_fake_llm = original_fake

    def test_use_fake_llm_policy(self):
        from app.reader import extractor
        original_fake = extractor.settings.use_fake_llm
        extractor.settings.use_fake_llm = True
        try:
            with patch(MOCK_LLM_PATH) as mock_llm:
                result = extract_policy(_MINIMAL_PNG + b"fake2", "policy.png")
                assert mock_llm.call_count == 0
                assert isinstance(result, PolicyResult)
                assert result.insurer_name == "ABC HEALTH INSURANCE CO. LTD."
        finally:
            extractor.settings.use_fake_llm = original_fake

    def test_429_quota_error_returns_clear_message_without_retry(self):
        call_count = 0

        def _raise_429(system_prompt, parts):
            nonlocal call_count
            call_count += 1
            raise LLMServiceError("ClientError", 429)

        with patch(MOCK_LLM_PATH, side_effect=_raise_429):
            result = extract_letter(_MINIMAL_PNG + b"quota429", "letter.png")
            assert isinstance(result, ErrorResult)
            assert "Gemini quota reached, please wait and try again." in result.error
            assert result.needs_user_action is True
            # Verified no LLM retries on 429
            assert call_count == 1

    def test_5xx_retries_with_delays_and_fails_with_clear_message(self):
        from app.reader.extractor import _call_llm
        slept_times = []

        class Fake503Error(Exception):
            status_code = 503

        with patch("app.reader.extractor._client.models.generate_content", side_effect=Fake503Error("Backend error")), \
             patch("time.sleep", side_effect=lambda s: slept_times.append(s)):
            with pytest.raises(LLMServiceError) as exc_info:
                _call_llm("test prompt", [])

            assert "Gemini is temporarily unavailable, please try again in a minute." in str(exc_info.value)
            assert slept_times == [3.0, 8.0]

    def test_5xx_retries_and_succeeds_on_second_retry(self):
        from app.reader.extractor import _call_llm
        from unittest.mock import MagicMock
        slept_times = []

        class Fake500Error(Exception):
            status_code = 500

        mock_resp = MagicMock()
        mock_resp.text = '{"success": true}'

        call_count = 0
        def _mock_gen(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                raise Fake500Error("Internal error")
            return mock_resp

        with patch("app.reader.extractor._client.models.generate_content", side_effect=_mock_gen), \
             patch("time.sleep", side_effect=lambda s: slept_times.append(s)):
            res = _call_llm("test prompt", [])
            assert res == '{"success": true}'
            assert call_count == 3
            assert slept_times == [3.0, 8.0]
