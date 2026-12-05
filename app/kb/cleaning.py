"""
app/kb/cleaning.py — Text cleaning for regulatory documents.

Normalises whitespace and unicode, removes soft hyphens, joins broken words,
drops repeated headers/footers.  Preserves Devanagari, numbers, clause
numbers and in-sentence punctuation exactly.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from typing import List, Optional

from app.kb.providers import Page


def devanagari_ratio(text: str) -> float:
    """Calculate the ratio of Devanagari letters to total alphabetic letters."""
    total_letters = 0
    devanagari_letters = 0
    for ch in text:
        if ch.isalpha():
            total_letters += 1
            if "\u0900" <= ch <= "\u097f" or "\ua8e0" <= ch <= "\ua8ff":
                devanagari_letters += 1
    if total_letters == 0:
        return 0.0
    return devanagari_letters / total_letters


def clean_text(text: str) -> str:
    """Clean a single text string without cross-page header detection."""
    # Unicode NFC normalisation
    text = unicodedata.normalize("NFC", text)

    # Remove soft hyphens (U+00AD)
    text = text.replace("\u00ad", "")

    # Join words broken by line-end hyphenation:
    # "regu-\nlation" -> "regulation"
    # Only join when a lowercase letter precedes the hyphen and follows on
    # the next line, so clause numbers like "1-2" are untouched.
    text = re.sub(r"([a-zA-Z])-\s*\n\s*([a-z])", r"\1\2", text)

    # Normalise runs of whitespace within lines (but keep newlines)
    text = re.sub(r"[^\S\n]+", " ", text)

    # Remove blank lines (keep single newlines between paragraphs)
    text = re.sub(r"\n{3,}", "\n\n", text)

    return text.strip()


def _detect_repeated_lines(pages: List[Page], threshold: float = 0.5) -> set[str]:
    """Find lines that appear on more than `threshold` fraction of pages.

    These are likely running headers or footers.
    """
    if len(pages) < 3:
        return set()

    line_counts: Counter[str] = Counter()
    page_count = len(pages)

    for page in pages:
        # Deduplicate within a single page
        seen_on_page: set[str] = set()
        for raw_line in page.text.split("\n"):
            line = raw_line.strip()
            if not line:
                continue
            # Normalise for comparison (collapse spaces)
            norm = re.sub(r"\s+", " ", line).strip()
            if norm and norm not in seen_on_page:
                seen_on_page.add(norm)
                line_counts[norm] += 1

    repeated = set()
    for line, count in line_counts.items():
        if count / page_count >= threshold:
            # Also skip bare page numbers
            repeated.add(line)

    return repeated


def _is_bare_page_number(line: str) -> bool:
    """Return True if the line is just a page number (possibly with dashes)."""
    stripped = line.strip()
    # Matches: "1", "- 1 -", "Page 1", "page 1 of 10", etc.
    return bool(re.match(r"^[-–—\s]*(page\s+)?\d{1,4}(\s+(of|/)\s+\d{1,4})?[-–—\s]*$", stripped, re.IGNORECASE))


def clean_pages(pages: List[Page]) -> List[Page]:
    """Clean a list of pages: remove repeated headers/footers and clean text."""
    repeated = _detect_repeated_lines(pages)

    cleaned: List[Page] = []
    for page in pages:
        lines = page.text.split("\n")
        kept_lines: List[str] = []
        for raw_line in lines:
            line_stripped = raw_line.strip()
            if not line_stripped:
                kept_lines.append("")
                continue
            norm = re.sub(r"\s+", " ", line_stripped).strip()
            if norm in repeated:
                continue
            if _is_bare_page_number(line_stripped):
                continue
            kept_lines.append(raw_line)

        cleaned_text = clean_text("\n".join(kept_lines))
        if cleaned_text:
            cleaned.append(
                Page(
                    page_number=page.page_number,
                    heading=page.heading,
                    text=cleaned_text,
                )
            )

    return cleaned
