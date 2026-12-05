"""
app/reader/pdf_utils.py — PyMuPDF helpers for the Document Reader module.

Provides:
  - validate_upload(file_bytes, filename) — size + format checks
  - pdf_to_parts(file_bytes, max_pages, dpi) — list of LLM-ready parts per page
"""
from __future__ import annotations

import logging
import unicodedata
from typing import NamedTuple

import fitz  # PyMuPDF

logger = logging.getLogger(__name__)

# Magic-byte signatures for supported types
_MAGIC: dict[str, bytes] = {
    "pdf": b"%PDF",
    "png": b"\x89PNG",
    "jpg": b"\xff\xd8\xff",
    "jpeg": b"\xff\xd8\xff",
}

_ALLOWED_EXTENSIONS = {"pdf", "jpg", "jpeg", "png"}
_MAX_SIZE = 10 * 1024 * 1024  # 10 MB


class UploadValidationError(ValueError):
    """Raised when an uploaded file fails format or size checks."""


class PagePart(NamedTuple):
    """Represents one page worth of content to be passed to the LLM."""
    kind: str              # "text" or "image"
    content: bytes | str   # bytes for image, str for text
    mime_type: str | None  # e.g. "image/png" for images, None for text
    page_number: int


def validate_upload(
    file_bytes: bytes,
    filename: str,
    max_size_bytes: int = _MAX_SIZE,
) -> str:
    """
    Check file size and format (by extension and magic bytes).

    Returns the detected file extension (lowercase).
    Raises UploadValidationError on failure.
    """
    if len(file_bytes) > max_size_bytes:
        raise UploadValidationError(
            f"File exceeds the {max_size_bytes / 1_048_576:g} MB limit "
            f"({len(file_bytes) / 1_048_576:.1f} MB uploaded)."
        )

    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in _ALLOWED_EXTENSIONS:
        raise UploadValidationError(
            f"Unsupported file type '.{ext}'. Allowed: PDF, JPG, JPEG, PNG."
        )

    magic = _MAGIC.get(ext, b"")
    if magic and not file_bytes.startswith(magic):
        raise UploadValidationError(
            f"File extension '.{ext}' does not match its content (magic bytes mismatch)."
        )

    return ext


def _rasterise_page(page: fitz.Page, dpi: int) -> bytes:
    """
    Render a PDF page to JPEG bytes (quality 80) at the given DPI,
    resizing so the longest side is at most 1600 px.
    """
    zoom = dpi / 72.0
    mat = fitz.Matrix(zoom, zoom)
    pix = page.get_pixmap(matrix=mat, alpha=False)

    max_dim = max(pix.width, pix.height)
    if max_dim > 1600:
        scale = 1600.0 / max_dim
        mat = fitz.Matrix(zoom * scale, zoom * scale)
        pix = page.get_pixmap(matrix=mat, alpha=False)

    return pix.tobytes("jpeg", jpg_quality=80)


def contains_non_latin(text: str) -> bool:
    """
    Check if text contains Devanagari characters (U+0900-U+097F)
    or any other non-Latin script characters.
    Ignores ASCII, Latin-1 Supplement, Latin Extended, whitespace, digits,
    and common ASCII/general punctuation.
    """
    for ch in text:
        # Check Devanagari block directly
        cp = ord(ch)
        if 0x0900 <= cp <= 0x097F:
            return True
        # Check script name via unicodedata
        cat = unicodedata.category(ch)
        # Only check letter / mark / number symbols
        if cat.startswith(("L", "M")):
            name = unicodedata.name(ch, "")
            # Latin letters have names like "LATIN SMALL LETTER A"
            if not name.startswith("LATIN"):
                return True
    return False


def pdf_to_parts(
    file_bytes: bytes,
    max_pages: int,
    text_min_chars: int,
    dpi: int = 120,
    force_rasterise_non_latin: bool = False,
    page_marker_for_images: bool = False,
) -> tuple[list[PagePart], int, bool]:
    """
    Convert a PDF into a list of PagePart objects (one per page).

    Strategy per page:
      - If force_rasterise_non_latin is True and the document or page has non-Latin text,
        or if the page text has non-Latin characters (e.g. Devanagari):
        rasterise at 120 DPI (or `dpi`) to JPEG (quality 80, max 1600px) and send as an image.
      - If pure Latin text layer has >= text_min_chars characters, send text.
      - Otherwise rasterise at `dpi` DPI to JPEG and send as image.

    Returns:
      (parts, total_pages, truncated)
      where `truncated` is True when total_pages > max_pages.
    """
    doc = fitz.open(stream=file_bytes, filetype="pdf")
    total_pages = doc.page_count
    truncated = total_pages > max_pages
    pages_to_read = min(total_pages, max_pages)

    # If force_rasterise_non_latin is True (e.g. for letters), check if any page contains non-Latin
    doc_has_non_latin = False
    if force_rasterise_non_latin:
        for i in range(pages_to_read):
            page_text = doc.load_page(i).get_text()
            if contains_non_latin(page_text):
                doc_has_non_latin = True
                break

    parts: list[PagePart] = []
    for i in range(pages_to_read):
        page = doc.load_page(i)
        page_number = i + 1
        text = page.get_text().strip()

        has_non_latin = contains_non_latin(text)
        should_rasterise_non_latin = has_non_latin or (force_rasterise_non_latin and doc_has_non_latin)

        if should_rasterise_non_latin:
            # Rasterise at 120 DPI (or configured dpi) as JPEG
            render_dpi = max(dpi, 120)
            jpg_bytes = _rasterise_page(page, render_dpi)
            if page_marker_for_images:
                parts.append(PagePart("text", f"--- PAGE {page_number} ---", None, page_number))
            parts.append(PagePart("image", jpg_bytes, "image/jpeg", page_number))
        elif len(text) >= text_min_chars:
            labelled = f"--- PAGE {page_number} ---\n{text}"
            parts.append(PagePart("text", labelled, None, page_number))
        else:
            jpg_bytes = _rasterise_page(page, dpi)
            if page_marker_for_images:
                parts.append(PagePart("text", f"--- PAGE {page_number} ---", None, page_number))
            parts.append(PagePart("image", jpg_bytes, "image/jpeg", page_number))

    doc.close()
    return parts, total_pages, truncated


def image_to_part(file_bytes: bytes, ext: str) -> PagePart:
    """
    Wrap a raw image file into a single PagePart,
    resizing so the longest side is at most 1600 px and converting to JPEG (quality 80).
    """
    try:
        doc = fitz.open(stream=file_bytes, filetype=ext)
        if doc.page_count > 0:
            pix = doc[0].get_pixmap()
            max_dim = max(pix.width, pix.height)
            if max_dim > 1600:
                scale = 1600.0 / max_dim
                mat = fitz.Matrix(scale, scale)
                pix = doc[0].get_pixmap(matrix=mat, alpha=False)
            jpg_bytes = pix.tobytes("jpeg", jpg_quality=80)
            doc.close()
            return PagePart("image", jpg_bytes, "image/jpeg", 1)
        doc.close()
    except Exception:
        pass
    mime = "image/png" if ext == "png" else "image/jpeg"
    return PagePart("image", file_bytes, mime, 1)
