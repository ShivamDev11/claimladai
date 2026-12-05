"""
app/kb/providers.py — Fetch document content from local files or Olostep.
"""
from __future__ import annotations

import html as html_lib
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Protocol

import fitz  # PyMuPDF

from app.kb.sources import Source

logger = logging.getLogger(__name__)

# Minimum characters per PDF page to consider the text layer usable
MIN_CHARS_PER_PAGE = 30

# ---------------------------------------------------------------------------
# Olostep API constants — VERIFY AGAINST OLOSTEP DOCS
# The endpoint, request fields and response shape below are based on
# publicly available Olostep documentation as of 2024.  Double-check
# against https://docs.olostep.com before relying on them.
# ---------------------------------------------------------------------------
OLOSTEP_API_BASE = "https://agent.olostep.com/olostep-p2p-incomingAPI"
OLOSTEP_TIMEOUT_S = 60


@dataclass
class Page:
    """A single page / section of a fetched document."""
    page_number: Optional[int]
    heading: Optional[str]
    text: str


class Provider(Protocol):
    """Common provider interface."""
    def fetch(self, source: Source) -> List[Page]: ...


class LocalFileProvider:
    """Reads documents from local files under data/raw/."""

    def __init__(self, base_dir: str | Path = "data/raw"):
        self.base_dir = Path(base_dir)

    def fetch(self, source: Source) -> List[Page]:
        if not source.local_file:
            raise ValueError(f"[{source.id}] no local_file specified")

        file_path = self.base_dir / source.local_file
        if not file_path.exists():
            raise FileNotFoundError(
                f"[{source.id}] local file not found: {file_path}"
            )

        suffix = file_path.suffix.lower()
        if suffix == ".pdf":
            return self._read_pdf(source, file_path)
        elif suffix in (".txt", ".md"):
            return self._read_text(source, file_path)
        elif suffix in (".html", ".htm"):
            return self._read_html(source, file_path)
        else:
            raise ValueError(
                f"[{source.id}] unsupported file type: {suffix}. "
                "Supported: .pdf, .txt, .md, .html"
            )

    def _read_pdf(self, source: Source, path: Path) -> List[Page]:
        pages: List[Page] = []
        doc = fitz.open(str(path))
        try:
            empty_page_count = 0
            for page_num in range(len(doc)):
                page = doc[page_num]
                text = page.get_text("text")
                if len(text.strip()) < MIN_CHARS_PER_PAGE:
                    empty_page_count += 1
                pages.append(
                    Page(
                        page_number=page_num + 1,  # 1-based
                        heading=None,
                        text=text,
                    )
                )
            # If most pages have no text, the PDF likely needs OCR
            if len(doc) > 0 and empty_page_count / len(doc) > 0.8:
                raise ValueError(
                    f"[{source.id}] PDF text layer is empty or garbled "
                    f"({empty_page_count}/{len(doc)} pages have < {MIN_CHARS_PER_PAGE} chars). "
                    "This file needs OCR before it can be indexed. "
                    "Try running it through an OCR tool (e.g. ocrmypdf) first."
                )
        finally:
            doc.close()

        if not pages:
            raise ValueError(f"[{source.id}] PDF has no pages: {path}")

        logger.info("[%s] read %d pages from %s", source.id, len(pages), path.name)
        return pages

    def _read_text(self, source: Source, path: Path) -> List[Page]:
        text = path.read_text(encoding="utf-8")
        if not text.strip():
            raise ValueError(f"[{source.id}] text file is empty: {path}")
        return [Page(page_number=None, heading=None, text=text)]

    def _read_html(self, source: Source, path: Path) -> List[Page]:
        raw = path.read_text(encoding="utf-8")
        # Strip HTML tags
        text = re.sub(r"<[^>]+>", " ", raw)
        # Decode HTML entities
        text = html_lib.unescape(text)
        if not text.strip():
            raise ValueError(f"[{source.id}] HTML file has no text content: {path}")
        return [Page(page_number=None, heading=None, text=text)]


class OlostepProvider:
    """Fetches web pages via the Olostep API.

    VERIFY AGAINST OLOSTEP DOCS — the endpoint, request body and response
    shape below are best-effort.  Check https://docs.olostep.com.
    """

    def __init__(self, api_key: str):
        # Never store in logs
        self._api_key = api_key

    def fetch(self, source: Source) -> List[Page]:
        import httpx

        # VERIFY AGAINST OLOSTEP DOCS: request structure
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "url": source.url,
            "formats": ["markdown"],
            "timeout": OLOSTEP_TIMEOUT_S,
        }

        logger.info("[%s] fetching via Olostep: %s", source.id, source.url)

        resp = httpx.post(
            OLOSTEP_API_BASE,
            json=payload,
            headers=headers,
            timeout=OLOSTEP_TIMEOUT_S + 10,
        )
        resp.raise_for_status()

        data = resp.json()

        # VERIFY AGAINST OLOSTEP DOCS: response shape
        # Expecting something like {"markdown_content": "..."} or {"text": "..."}
        content = (
            data.get("markdown_content")
            or data.get("text_content")
            or data.get("text")
            or data.get("content")
            or ""
        )

        if not content.strip():
            raise ValueError(
                f"[{source.id}] Olostep returned empty content for {source.url}"
            )

        return [Page(page_number=None, heading=None, text=content)]


def get_provider(source: Source, *, olostep_api_key: str | None = None,
                 raw_dir: str | Path = "data/raw") -> Provider:
    """Select the appropriate provider for a source."""
    if source.local_file:
        return LocalFileProvider(base_dir=raw_dir)
    if olostep_api_key:
        return OlostepProvider(api_key=olostep_api_key)
    raise ValueError(
        f"[{source.id}] no local_file and OLOSTEP_API_KEY not set. "
        "Either download the document to data/raw/ and set local_file in sources.yaml, "
        "or set the OLOSTEP_API_KEY environment variable."
    )
