"""
app/reader/extractor.py — Core extraction logic for the Document Reader module.

Public API:
  extract_letter(file_bytes, filename) -> LetterResult | ErrorResult
  extract_policy(file_bytes, filename) -> PolicyResult | ErrorResult
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
import unicodedata
import uuid
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types

from app.config import settings
from app.reader.pdf_utils import (
    PagePart,
    UploadValidationError,
    image_to_part,
    pdf_to_parts,
    validate_upload,
)
from app.reader.prompts import CASE_DOCUMENT_PROMPT, LETTER_PROMPT, POLICY_PROMPT
from app.reader.schemas import (
    DocumentType,
    ErrorResult,
    HistoricalAwardResult,
    Exclusion,
    LetterResult,
    PagedText,
    PolicyResult,
    RejectionCategory,
    SubLimit,
    WaitingPeriod,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# LLM client — created once at module import
# ---------------------------------------------------------------------------

_client = genai.Client(api_key=settings.gemini_api_key)


# ---------------------------------------------------------------------------
# Custom exception
# ---------------------------------------------------------------------------

class LLMServiceError(RuntimeError):
    """
    Wraps any provider exception, exposing only the class name and HTTP status.
    Never stores API key or document content.
    """
    def __init__(self, exc_class: str, http_status: int | None = None):
        self.exc_class = exc_class
        self.http_status = http_status
        status_part = f" (HTTP {http_status})" if http_status is not None else ""
        if http_status == 429:
            super().__init__("Gemini quota reached, please wait and try again.")
        elif http_status in (500, 502, 503, 504):
            super().__init__("Gemini is temporarily unavailable, please try again in a minute.")
        else:
            super().__init__(f"LLM provider error: {exc_class}{status_part}")


class UnsupportedDocumentTypeError(ValueError):
    """Raised when a document is not supported by the selected reader."""

    def __init__(
        self,
        message: str = (
            "Unsupported document type. Upload an insurer-issued health insurance "
            "claim rejection or repudiation letter."
        ),
    ) -> None:
        super().__init__(message)


# ---------------------------------------------------------------------------
# Process-local cache only; extracted claim data must not be persisted to disk.
# ---------------------------------------------------------------------------

_MEMORY_CACHE: dict[str, dict[str, Any]] = {}


def _get_cache_key(file_bytes: bytes, endpoint: str) -> str:
    """Return SHA-256 hash of file bytes and endpoint name."""
    h = hashlib.sha256()
    h.update(file_bytes)
    h.update(endpoint.encode("utf-8"))
    return h.hexdigest()


def _get_cached_result(file_bytes: bytes, endpoint: str) -> dict[str, Any] | None:
    """Check the process-local result cache."""
    cache_key = _get_cache_key(file_bytes, endpoint)
    if cache_key in _MEMORY_CACHE:
        logger.info("Cache hit in process memory for endpoint=%s", endpoint)
        return _MEMORY_CACHE[cache_key]
    return None


def _set_cached_result(file_bytes: bytes, endpoint: str, data: dict[str, Any]) -> None:
    """Cache results in memory for the lifetime of the process only."""
    cache_key = _get_cache_key(file_bytes, endpoint)
    _MEMORY_CACHE[cache_key] = data


def _load_fake_json(endpoint: str) -> dict[str, Any]:
    """Load sample fake JSON based on endpoint."""
    filename = "fake_letter.json" if endpoint == "letter" else "fake_policy.json"
    candidates = [
        Path("samples") / filename,
        Path("tests/samples") / filename,
        Path(__file__).resolve().parent.parent.parent / "samples" / filename,
    ]
    for p in candidates:
        if p.is_file():
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
    raise FileNotFoundError(f"Fake sample file {filename} not found.")


# ---------------------------------------------------------------------------
# Single LLM call wrapper
# ---------------------------------------------------------------------------

def _call_llm(system_prompt: str, parts: list[Any]) -> str:
    """
    Send a request to the configured Gemini model and return the raw text.

    Args:
        system_prompt: The system instruction.
        parts: A list of types.Part objects (text or image).

    Raises:
        LLMServiceError: on any provider exception.
    """
    delays = [3.0, 8.0]
    max_attempts = len(delays) + 1  # 1 initial + 2 retries = 3 attempts total

    for attempt in range(max_attempts):
        try:
            response = _client.models.generate_content(
                model=settings.llm_model,
                contents=parts,
                config=types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    temperature=0,
                    response_mime_type="application/json",
                ),
            )
            return response.text
        except Exception as exc:
            exc_class = type(exc).__name__
            http_status: int | None = None
            # Try to extract an HTTP status code from common exception shapes
            for attr in ("status_code", "code", "status"):
                val = getattr(exc, attr, None)
                if isinstance(val, int):
                    http_status = val
                    break

            # Never retry on 429 or quota errors
            if http_status == 429:
                raise LLMServiceError(exc_class, http_status) from exc

            # On 5xx errors (e.g. 500, 503), retry up to 2 times with waits of 3s then 8s
            if http_status in (500, 502, 503, 504) and attempt < len(delays):
                sleep_sec = delays[attempt]
                logger.warning(
                    "LLM call received HTTP %s (%s). Retrying in %.1fs (attempt %d/%d)...",
                    http_status, exc_class, sleep_sec, attempt + 1, len(delays)
                )
                time.sleep(sleep_sec)
                continue

            raise LLMServiceError(exc_class, http_status) from exc


# ---------------------------------------------------------------------------
# JSON / markdown fence stripping
# ---------------------------------------------------------------------------

_FENCE_RE = re.compile(r"^```(?:json)?\s*\n?(.*?)\n?```\s*$", re.DOTALL | re.IGNORECASE)


def _strip_fences(text: str) -> str:
    """Remove markdown code fences if present."""
    m = _FENCE_RE.match(text.strip())
    return m.group(1).strip() if m else text.strip()


# ---------------------------------------------------------------------------
# Parts → Gemini types.Part conversion
# ---------------------------------------------------------------------------

def _build_genai_parts(page_parts: list[PagePart]) -> list[Any]:
    result: list[Any] = []
    for pp in page_parts:
        if pp.kind == "image":
            assert isinstance(pp.content, bytes)
            result.append(types.Part.from_bytes(data=pp.content, mime_type=pp.mime_type))
        else:
            assert isinstance(pp.content, str)
            result.append(types.Part.from_text(text=pp.content))
    return result


# ---------------------------------------------------------------------------
# Parse + validate with one retry
# ---------------------------------------------------------------------------

def _parse_letter(raw: str) -> LetterResult:
    data = json.loads(_strip_fences(raw))
    if data.get("document_type") not in (
        DocumentType.insurer_rejection_letter.value,
        DocumentType.rejection_letter.value,
    ):
        raise UnsupportedDocumentTypeError()
    return LetterResult.model_validate(data)


def _parse_case_document(raw: str) -> LetterResult | HistoricalAwardResult:
    data = json.loads(_strip_fences(raw))
    document_type = data.get("document_type")
    if document_type in (
        DocumentType.insurer_rejection_letter.value,
        DocumentType.rejection_letter.value,
    ):
        return _parse_letter(raw)
    if document_type == "INSURANCE_OMBUDSMAN_AWARD":
        return HistoricalAwardResult.model_validate(data)
    raise UnsupportedDocumentTypeError(
        "Unsupported document type. Upload an insurer-issued health insurance "
        "claim rejection or repudiation letter, or a historical Insurance Ombudsman award."
    )


def _parse_policy(raw: str) -> PolicyResult:
    data = json.loads(_strip_fences(raw))
    if data.get("document_type") not in (
        None,
        DocumentType.health_insurance_policy.value,
        DocumentType.customer_information_sheet.value,
    ):
        raise UnsupportedDocumentTypeError(
            "Unsupported document type. Upload health insurance policy wording "
            "or a customer information sheet."
        )
    return PolicyResult.model_validate(data)


def _llm_with_retry(
    system_prompt: str,
    parts: list[Any],
    parse_fn,
    request_id: str,
):
    """Call LLM, parse, retry once on failure. Returns parsed result or raises."""
    raw = _call_llm(system_prompt, parts)
    try:
        return parse_fn(raw)
    except UnsupportedDocumentTypeError:
        raise
    except (json.JSONDecodeError, Exception) as first_err:
        logger.warning("[%s] First parse failed (%s), retrying", request_id, type(first_err).__name__)
        retry_note = types.Part.from_text(
            text=(
                f"Your previous response failed validation with this error: {type(first_err).__name__}: {first_err}. "
                "Return ONLY valid JSON matching the schema, with no extra text."
            )
        )
        raw2 = _call_llm(system_prompt, parts + [retry_note])
        return parse_fn(raw2)  # Let this propagate if it fails again


# ---------------------------------------------------------------------------
# Post-processing helpers
# ---------------------------------------------------------------------------

def is_garbled_text(val: Any) -> bool:
    """
    Check if a string contains replacement character U+FFFD,
    or an unusually high ratio of isolated Devanagari combining marks to base characters.
    """
    if not isinstance(val, str) or not val:
        return False

    # Check for replacement character
    if "\ufffd" in val:
        return True

    # Check Devanagari combining mark to base character ratio
    # Devanagari base consonants and vowels: 0x0904 - 0x0939, 0x0958 - 0x0961
    # Devanagari combining marks (matras, virama, anusvara, etc.): 0x0901-0x0903, 0x093A-0x094F, 0x0951-0x0957, 0x0962-0x0963
    marks = 0
    bases = 0
    isolated_marks = 0

    for i, ch in enumerate(val):
        cp = ord(ch)
        if 0x0900 <= cp <= 0x097F:
            cat = unicodedata.category(ch)
            if cat.startswith("M"):
                marks += 1
                # If mark is preceded by a non-Devanagari char or whitespace, it's isolated
                if i == 0 or not (0x0900 <= ord(val[i - 1]) <= 0x097F) or val[i - 1].isspace():
                    isolated_marks += 1
            elif cat.startswith("L"):
                bases += 1

    # If there are isolated combining marks (marks with no base consonant/vowel)
    if isolated_marks > 1 or (isolated_marks >= 1 and bases == 0):
        return True

    # If marks outnumber bases significantly (normal Hindi has roughly 0.3 - 0.7 marks per base)
    if bases > 0 and (marks / bases) > 1.8:
        return True
    elif bases == 0 and marks > 0:
        return True

    return False


def _has_garbled_values(data: Any) -> bool:
    """Recursively inspect extracted values for garbled text."""
    if isinstance(data, str):
        return is_garbled_text(data)
    elif isinstance(data, dict):
        return any(_has_garbled_values(v) for v in data.values())
    elif isinstance(data, (list, tuple)):
        return any(_has_garbled_values(item) for item in data)
    elif hasattr(data, "__dict__"):
        return any(_has_garbled_values(v) for v in data.__dict__.values())
    return False


def _apply_letter_flags(result: LetterResult) -> LetterResult:
    """Set needs_user_action based on extraction quality signals and validate amounts/confidence."""
    # 1. Garbled text check
    if _has_garbled_values(result):
        result.needs_user_action = True
        result.user_action_reason = "Text could not be read reliably, please upload a clearer file or photo."
        return result

    # 2. Medium confidence on amount or date fields -> append field name to unreadable_or_missing
    date_amount_fields = {
        "admission_date",
        "discharge_date",
        "letter_date",
        "claimed_amount",
        "approved_amount",
        "rejected_amount",
    }
    for field_name, conf in result.field_confidence.items():
        if conf == "medium" and field_name in date_amount_fields:
            if field_name not in result.unreadable_or_missing:
                result.unreadable_or_missing.append(field_name)

    # 3. Amount verbatim verification
    # If claimed_amount is non-null but claimed_amount_verbatim is null or empty
    if result.claimed_amount is not None:
        if not result.claimed_amount_verbatim or not result.claimed_amount_verbatim.strip():
            result.claimed_amount = None
            if "claimed_amount" not in result.unreadable_or_missing:
                result.unreadable_or_missing.append("claimed_amount")

    # If approved_amount is non-null but approved_amount_verbatim is null or empty
    if result.approved_amount is not None:
        if not result.approved_amount_verbatim or not result.approved_amount_verbatim.strip():
            result.approved_amount = None
            if "approved_amount" not in result.unreadable_or_missing:
                result.unreadable_or_missing.append("approved_amount")

    # If rejected_amount is non-null but rejected_amount_verbatim is null or empty
    if result.rejected_amount is not None:
        if not result.rejected_amount_verbatim or not result.rejected_amount_verbatim.strip():
            result.rejected_amount = None
            if "rejected_amount" not in result.unreadable_or_missing:
                result.unreadable_or_missing.append("rejected_amount")

    # If rejected_amount equals claimed_amount and rejected_amount_verbatim is not a distinct snippet from claimed_amount_verbatim
    if (
        result.claimed_amount is not None
        and result.rejected_amount is not None
        and result.claimed_amount == result.rejected_amount
    ):
        norm_claimed = _normalise(result.claimed_amount_verbatim or "")
        norm_rejected = _normalise(result.rejected_amount_verbatim or "")
        if not norm_rejected or norm_rejected == norm_claimed:
            result.rejected_amount = None
            if "rejected_amount" not in result.unreadable_or_missing:
                result.unreadable_or_missing.append("rejected_amount")

    # 4. Low confidence and unclear category flags
    low_count = sum(1 for v in result.field_confidence.values() if v == "low")
    if result.rejection_category == RejectionCategory.unclear:
        result.needs_user_action = True
        if low_count > 3:
            result.user_action_reason = "Photo is unclear, please upload a clearer image."
        else:
            result.user_action_reason = "The letter does not clearly state a reason. Ask the insurer for the reason in writing."
    elif low_count > 3:
        result.needs_user_action = True
        result.user_action_reason = (
            f"Photo is unclear ({low_count} fields have low confidence), "
            "please upload a clearer image."
        )
    return result


def _apply_policy_flags(result: PolicyResult) -> PolicyResult:
    """Set needs_user_action if no structured content was extracted or if garbled."""
    if _has_garbled_values(result):
        result.needs_user_action = True
        result.user_action_reason = "Text could not be read reliably, please upload a clearer file or photo."
        return result

    if not result.waiting_periods and not result.exclusions and not result.sub_limits and not result.co_payments:
        result.needs_user_action = True
        result.user_action_reason = (
            "No waiting periods, exclusions or sub-limits were found. "
            "The document may not be a standard health insurance policy, "
            "or the content may be unreadable."
        )
    return result


# ---------------------------------------------------------------------------
# Chunk merge for large policies
# ---------------------------------------------------------------------------

def _normalise(text: str) -> str:
    """Normalise whitespace and unicode for deduplication."""
    text = unicodedata.normalize("NFKC", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def _merge_policy_chunks(chunks: list[PolicyResult], total_pages: int, max_pages: int) -> PolicyResult:
    """Merge multiple PolicyResult chunks into one, deduplicating list fields."""

    def _dedup_list(items: list, key_fn) -> list:
        seen: set[str] = set()
        out = []
        for item in items:
            k = _normalise(key_fn(item))
            if k not in seen:
                seen.add(k)
                out.append(item)
        return out

    merged = PolicyResult()

    # Scalar fields: first non-null wins
    if chunks:
        merged.document_type = chunks[0].document_type
    for chunk in chunks:
        for field in (
            "insurer_name",
            "product_name",
            "uin",
            "version_label",
            "version_year",
            "version_effective_date",
            "version_end_date",
            "policy_number",
            "policy_start_date",
            "policy_end_date",
            "sum_insured",
            "continuous_coverage_years",
        ):
            if getattr(merged, field) is None and getattr(chunk, field) is not None:
                setattr(merged, field, getattr(chunk, field))

        # PagedText: first non-null verbatim wins
        for field in ("claim_intimation_rules", "grievance_process"):
            cur: PagedText = getattr(merged, field)
            new: PagedText = getattr(chunk, field)
            if cur.verbatim is None and new.verbatim is not None:
                setattr(merged, field, new)

        # Lists: accumulate then dedup
        merged.waiting_periods.extend(chunk.waiting_periods)
        merged.exclusions.extend(chunk.exclusions)
        merged.sub_limits.extend(chunk.sub_limits)
        merged.co_payments.extend(chunk.co_payments)

        # Merge unreadable_or_missing
        for item in chunk.unreadable_or_missing:
            if item not in merged.unreadable_or_missing:
                merged.unreadable_or_missing.append(item)
        seen_missing = {
            (item.field, item.reason, item.detail)
            for item in merged.missing_fields
        }
        for item in chunk.missing_fields:
            identity = (item.field, item.reason, item.detail)
            if identity not in seen_missing:
                merged.missing_fields.append(item)
                seen_missing.add(identity)

    # Deduplicate list fields by verbatim
    merged.waiting_periods = _dedup_list(merged.waiting_periods, lambda x: x.verbatim)
    merged.exclusions = _dedup_list(merged.exclusions, lambda x: x.verbatim)
    merged.sub_limits = _dedup_list(merged.sub_limits, lambda x: x.verbatim)
    merged.co_payments = _dedup_list(merged.co_payments, lambda x: x.verbatim)

    return merged


# ---------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------

def extract_letter(file_bytes: bytes, filename: str) -> LetterResult | ErrorResult:
    """
    Extract structured data from a rejection letter image or PDF.

    Args:
        file_bytes: Raw file content (in-memory, never stored).
        filename: Original filename (used for extension check only).

    Returns:
        LetterResult on success, ErrorResult on irrecoverable failure.
    """
    request_id = str(uuid.uuid4())[:8]
    t0 = time.monotonic()

    try:
        ext = validate_upload(
            file_bytes,
            filename,
            max_size_bytes=settings.max_file_size_bytes,
        )
    except UploadValidationError:
        raise  # Re-raise for the API layer to convert to 422

    try:
        cached = _get_cached_result(file_bytes, "letter")
        if cached is not None:
            return _parse_letter(json.dumps(cached))

        if settings.use_fake_llm:
            logger.info("[%s] USE_FAKE_LLM is enabled, returning fake_letter.json", request_id)
            fake_data = _load_fake_json("letter")
            result = LetterResult.model_validate(fake_data)
            _set_cached_result(file_bytes, "letter", result.model_dump())
            return result

        if ext == "pdf":
            page_parts, total_pages, truncated = pdf_to_parts(
                file_bytes,
                max_pages=settings.max_pages,
                text_min_chars=settings.text_layer_min_chars,
                dpi=settings.rasterise_dpi,
                force_rasterise_non_latin=True,
                page_marker_for_images=True,
            )
            logger.info("[%s] letter PDF %d pages (total=%d, truncated=%s)",
                        request_id, len(page_parts), total_pages, truncated)
        else:
            page_part = image_to_part(file_bytes, ext)
            page_parts = [page_part]
            total_pages = 1
            truncated = False
            logger.info("[%s] letter image ext=%s", request_id, ext)

        genai_parts = _build_genai_parts(page_parts)
        result: LetterResult = _llm_with_retry(LETTER_PROMPT, genai_parts, _parse_letter, request_id)

        if truncated:
            result.needs_user_action = True
            result.user_action_reason = (
                f"Only pages 1-{settings.max_pages} of {total_pages} were read. "
                "Results may be incomplete."
            )
        else:
            result = _apply_letter_flags(result)

        _set_cached_result(file_bytes, "letter", result.model_dump())
        latency = time.monotonic() - t0
        logger.info("[%s] letter success ext=%s latency=%.2fs", request_id, ext, latency)
        return result

    except UnsupportedDocumentTypeError as exc:
        logger.info("[%s] unsupported letter document", request_id)
        return ErrorResult(error=str(exc), needs_user_action=True)
    except LLMServiceError as exc:
        latency = time.monotonic() - t0
        logger.error("[%s] letter LLM error %s latency=%.2fs", request_id, exc, latency)
        return ErrorResult(error=str(exc), needs_user_action=True)
    except (json.JSONDecodeError, Exception) as exc:
        latency = time.monotonic() - t0
        logger.error("[%s] letter parse error %s latency=%.2fs",
                     request_id, type(exc).__name__, latency)
        return ErrorResult(
            error=f"Failed to parse LLM response: {type(exc).__name__}",
            needs_user_action=True,
        )


def extract_case_document(
    file_bytes: bytes,
    filename: str,
) -> LetterResult | HistoricalAwardResult | ErrorResult:
    """Classify document content and extract a rejection letter or Ombudsman award."""
    request_id = str(uuid.uuid4())[:8]
    t0 = time.monotonic()
    try:
        ext = validate_upload(
            file_bytes,
            filename,
            max_size_bytes=settings.max_file_size_bytes,
        )
    except UploadValidationError:
        raise

    try:
        cached = _get_cached_result(file_bytes, "case_document")
        if cached is not None:
            return _parse_case_document(json.dumps(cached))

        if settings.use_fake_llm:
            result = _parse_case_document(json.dumps(_load_fake_json("letter")))
        else:
            if ext == "pdf":
                page_parts, total_pages, truncated = pdf_to_parts(
                    file_bytes,
                    max_pages=settings.max_pages,
                    text_min_chars=settings.text_layer_min_chars,
                    dpi=settings.rasterise_dpi,
                    force_rasterise_non_latin=True,
                    page_marker_for_images=True,
                )
            else:
                page_parts = [image_to_part(file_bytes, ext)]
                total_pages = 1
                truncated = False

            result: LetterResult | HistoricalAwardResult = _llm_with_retry(
                CASE_DOCUMENT_PROMPT,
                _build_genai_parts(page_parts),
                _parse_case_document,
                request_id,
            )

        if not settings.use_fake_llm and truncated:
            limit_warning = (
                f"Only pages 1-{settings.max_pages} of {total_pages} were read. "
                "Results may be incomplete."
            )
            if isinstance(result, LetterResult):
                result.needs_user_action = True
                result.user_action_reason = limit_warning
            else:
                result.extraction_warning = limit_warning
        elif isinstance(result, LetterResult):
            result = _apply_letter_flags(result)
        _set_cached_result(file_bytes, "case_document", result.model_dump())
        logger.info(
            "[%s] case document success ext=%s type=%s latency=%.2fs",
            request_id,
            ext,
            result.document_type,
            time.monotonic() - t0,
        )
        return result
    except UnsupportedDocumentTypeError as exc:
        logger.info("[%s] unsupported case document", request_id)
        return ErrorResult(error=str(exc), needs_user_action=True)
    except LLMServiceError as exc:
        logger.error(
            "[%s] case document LLM error %s latency=%.2fs",
            request_id,
            exc,
            time.monotonic() - t0,
        )
        return ErrorResult(error=str(exc), needs_user_action=True)
    except Exception as exc:
        logger.error(
            "[%s] case document parse error %s latency=%.2fs",
            request_id,
            type(exc).__name__,
            time.monotonic() - t0,
        )
        return ErrorResult(
            error=f"Failed to parse LLM response: {type(exc).__name__}",
            needs_user_action=True,
        )


def extract_policy(file_bytes: bytes, filename: str) -> PolicyResult | ErrorResult:
    """
    Extract structured data from a health insurance policy document.

    Args:
        file_bytes: Raw file content (in-memory, never stored).
        filename: Original filename (used for extension check only).

    Returns:
        PolicyResult on success, ErrorResult on irrecoverable failure.
    """
    request_id = str(uuid.uuid4())[:8]
    t0 = time.monotonic()
    chunk_size = settings.policy_chunk_size

    try:
        ext = validate_upload(
            file_bytes,
            filename,
            max_size_bytes=settings.max_file_size_bytes,
        )
    except UploadValidationError:
        raise

    try:
        cached = _get_cached_result(file_bytes, "policy")
        if cached is not None:
            return PolicyResult.model_validate(cached)

        if settings.use_fake_llm:
            logger.info("[%s] USE_FAKE_LLM is enabled, returning fake_policy.json", request_id)
            fake_data = _load_fake_json("policy")
            result = PolicyResult.model_validate(fake_data)
            _set_cached_result(file_bytes, "policy", result.model_dump())
            return result

        if ext == "pdf":
            page_parts, total_pages, truncated = pdf_to_parts(
                file_bytes,
                max_pages=settings.max_pages,
                text_min_chars=settings.text_layer_min_chars,
                dpi=settings.rasterise_dpi,
                force_rasterise_non_latin=False,
                page_marker_for_images=True,
            )
            logger.info("[%s] policy PDF %d pages (total=%d, truncated=%s)",
                        request_id, len(page_parts), total_pages, truncated)
        else:
            page_part = image_to_part(file_bytes, ext)
            page_parts = [page_part]
            total_pages = 1
            truncated = False
            logger.info("[%s] policy image ext=%s", request_id, ext)

        # Chunk policy PDFs > chunk_size pages
        if len(page_parts) > chunk_size:
            chunks_data: list[PolicyResult] = []
            for start in range(0, len(page_parts), chunk_size):
                if start > 0:
                    time.sleep(1.5)  # Pace multi-chunk calls to avoid hitting per-minute RPM rate limits
                chunk_parts = page_parts[start : start + chunk_size]
                genai_parts = _build_genai_parts(chunk_parts)
                chunk_result: PolicyResult = _llm_with_retry(
                    POLICY_PROMPT, genai_parts, _parse_policy, request_id
                )
                chunks_data.append(chunk_result)
            result = _merge_policy_chunks(chunks_data, total_pages, settings.max_pages)
        else:
            genai_parts = _build_genai_parts(page_parts)
            result = _llm_with_retry(POLICY_PROMPT, genai_parts, _parse_policy, request_id)

        if truncated:
            result.needs_user_action = True
            result.user_action_reason = (
                f"Only pages 1-{settings.max_pages} of {total_pages} were read. "
                "Results may be incomplete."
            )
        else:
            result = _apply_policy_flags(result)

        _set_cached_result(file_bytes, "policy", result.model_dump())
        latency = time.monotonic() - t0
        logger.info("[%s] policy success ext=%s latency=%.2fs", request_id, ext, latency)
        return result

    except UnsupportedDocumentTypeError as exc:
        logger.info("[%s] unsupported policy document", request_id)
        return ErrorResult(error=str(exc), needs_user_action=True)
    except LLMServiceError as exc:
        latency = time.monotonic() - t0
        logger.error("[%s] policy LLM error %s latency=%.2fs", request_id, exc, latency)
        return ErrorResult(error=str(exc), needs_user_action=True)
    except (json.JSONDecodeError, Exception) as exc:
        latency = time.monotonic() - t0
        logger.error("[%s] policy parse error %s latency=%.2fs",
                     request_id, type(exc).__name__, latency)
        return ErrorResult(
            error=f"Failed to parse LLM response: {type(exc).__name__}",
            needs_user_action=True,
        )
