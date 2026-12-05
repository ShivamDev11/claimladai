"""
app/kb/chunker.py — Structure-aware chunking of regulatory documents.

Starts new chunks at headings and clause patterns.  Target 600–1200 chars,
hard max 1500, ~150-char overlap only when a clause must be split.
Page attribution is strictly derived from character offsets within the per-page
text, never from the page of the nearest heading.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional

from app.kb.cleaning import devanagari_ratio
from app.kb.providers import Page

# Target and limit constants
TARGET_MIN = 600
TARGET_MAX = 1200
HARD_MAX = 1500
OVERLAP_CHARS = 150

# Patterns that signal a new structural section
# Matches: "1.", "1.1", "1.1.1", "(a)", "(i)", "(1)",
#          "Regulation 5", "Clause 4", "CHAPTER III", "Part A"
# Also: ALL-CAPS headings (3+ words, no lowercase)
_CLAUSE_PATTERN = re.compile(
    r"^(?:"
    r"\d{1,3}(?:\.\d{1,3}){0,3}\.?\s"       # 1. / 1.1 / 1.1.1
    r"|"
    r"\([a-z]{1,3}\)\s"                       # (a) / (ii)
    r"|"
    r"\(\d{1,3}\)\s"                          # (1) / (12)
    r"|"
    r"(?:Regulation|Clause|Section|Article|Rule|Schedule|Annexure|Appendix|CHAPTER|Chapter|Part)\s+\S"
    r")",
    re.MULTILINE,
)

_HEADING_PATTERN = re.compile(
    r"^[A-Z][A-Z0-9\s:–—-]{4,}$",           # ALL-CAPS heading line
    re.MULTILINE,
)


@dataclass
class Chunk:
    """A single chunk of regulatory text."""
    text: str
    section_label: Optional[str]
    page_start: Optional[int]
    page_end: Optional[int]
    chunk_index: int


def _extract_section_label(text: str) -> Optional[str]:
    """Try to extract the section/clause label from the start of text."""
    first_line = text.split("\n", 1)[0].strip()

    # Check for clause pattern at start
    m = _CLAUSE_PATTERN.match(first_line)
    if m:
        return first_line[:80].strip()

    # Check if it looks like a heading (ALL CAPS, short)
    if _HEADING_PATTERN.match(first_line) and len(first_line) < 100:
        return first_line.strip()

    return None


def _is_section_start(line: str) -> bool:
    """Check if a line starts a new section or clause."""
    stripped = line.strip()
    if not stripped:
        return False
    if _CLAUSE_PATTERN.match(stripped):
        return True
    if _HEADING_PATTERN.match(stripped) and len(stripped) < 100:
        return True
    return False


def _split_at_sentence_end(text: str, max_len: int) -> int:
    """Find the best split point at a sentence end within max_len."""
    best = -1
    for m in re.finditer(r"[.!?]\s", text[:max_len]):
        pos = m.end()
        if pos <= max_len:
            best = pos
    for m in re.finditer(r"\n\n", text[:max_len]):
        pos = m.start()
        if pos <= max_len and pos > best:
            best = pos
    return best


def _offset_to_page(
    offset: int,
    page_offsets: List[tuple[int, int, Optional[int]]],
) -> Optional[int]:
    """Given a character offset in the combined document text, return the 1-based page index."""
    if not page_offsets:
        return None
    for start, end, p_num in page_offsets:
        if start <= offset < end:
            return p_num
        if offset < start:
            return p_num
    return page_offsets[-1][2]


def _split_long_chunk(
    text: str,
    section_label: Optional[str],
    pending_abs_start: int,
    page_offsets: List[tuple[int, int, Optional[int]]],
    start_index: int,
) -> List[Chunk]:
    """Split a chunk that exceeds HARD_MAX with word-boundary overlap."""
    chunks: List[Chunk] = []
    remaining = text
    current_abs_start = pending_abs_start
    idx = start_index

    while remaining:
        if len(remaining) <= HARD_MAX:
            sub_start = current_abs_start
            sub_end = current_abs_start + len(remaining)
            p_start = _offset_to_page(sub_start, page_offsets)
            p_end = _offset_to_page(max(sub_start, sub_end - 1), page_offsets)
            chunks.append(Chunk(
                text=remaining.strip(),
                section_label=section_label,
                page_start=p_start,
                page_end=p_end,
                chunk_index=idx,
            ))
            break

        # Find split point: prefer sentence end near TARGET_MAX
        split_at = _split_at_sentence_end(remaining, TARGET_MAX)
        if split_at < TARGET_MIN:
            split_at = _split_at_sentence_end(remaining, HARD_MAX)
        if split_at < TARGET_MIN:
            split_at = HARD_MAX

        sub_start = current_abs_start
        sub_end = current_abs_start + split_at
        p_start = _offset_to_page(sub_start, page_offsets)
        p_end = _offset_to_page(max(sub_start, sub_end - 1), page_offsets)

        chunks.append(Chunk(
            text=remaining[:split_at].strip(),
            section_label=section_label,
            page_start=p_start,
            page_end=p_end,
            chunk_index=idx,
        ))

        # Apply overlap starting at a word boundary (never mid-word)
        overlap_start = max(0, split_at - OVERLAP_CHARS)
        if overlap_start > 0 and overlap_start < len(remaining):
            # If in the middle of a word, move backward to the start of the word
            if not remaining[overlap_start - 1].isspace() and not remaining[overlap_start].isspace():
                while overlap_start > 0 and not remaining[overlap_start - 1].isspace():
                    overlap_start -= 1
            # Advance past any leading whitespace
            while overlap_start < len(remaining) and remaining[overlap_start].isspace():
                overlap_start += 1

        current_abs_start = current_abs_start + overlap_start
        remaining = remaining[overlap_start:].strip()
        idx += 1

    return chunks


def chunk_pages(
    pages: List[Page],
    title: str = "",
    drop_devanagari: bool = False,
) -> List[Chunk]:
    """Chunk cleaned pages into retrieval-sized pieces.

    Parameters
    ----------
    pages : cleaned pages from a document
    title : document title (used for embedding text, not stored in chunk)
    drop_devanagari : if True, drop any chunk whose Devanagari ratio exceeds 20%

    Returns
    -------
    List of Chunk objects with chunk_index values starting from 0.
    """
    if not pages:
        return []

    # Map character offsets to 1-based page numbers
    page_offsets: List[tuple[int, int, Optional[int]]] = []
    text_parts: List[str] = []
    current_offset = 0

    for page in pages:
        p_text = page.text
        p_len = len(p_text)
        page_offsets.append((current_offset, current_offset + p_len, page.page_number))
        text_parts.append(p_text)
        current_offset += p_len + 2  # account for "\n\n" separator between pages

    doc_text = "\n\n".join(text_parts)

    # Split doc_text into lines with character positions
    lines_with_pos: List[tuple[str, int, int]] = []
    line_start = 0
    for line in doc_text.split("\n"):
        line_len = len(line)
        lines_with_pos.append((line, line_start, line_start + line_len))
        line_start += line_len + 1  # account for newline

    # Group lines into structural blocks
    blocks: List[dict] = []  # {text, start_char, end_char, label}
    current_lines: List[str] = []
    current_start = lines_with_pos[0][1] if lines_with_pos else 0
    current_end = current_start

    for line_text, l_start, l_end in lines_with_pos:
        if _is_section_start(line_text) and current_lines:
            block_content = "\n".join(current_lines).strip()
            if block_content:
                blocks.append({
                    "text": block_content,
                    "start_char": current_start,
                    "end_char": current_end,
                    "label": _extract_section_label(block_content),
                })
            current_lines = []
            current_start = l_start

        current_lines.append(line_text)
        current_end = l_end

    if current_lines:
        block_content = "\n".join(current_lines).strip()
        if block_content:
            blocks.append({
                "text": block_content,
                "start_char": current_start,
                "end_char": current_end,
                "label": _extract_section_label(block_content),
            })

    # Merge small blocks and split large ones
    chunks: List[Chunk] = []
    chunk_index = 0
    pending_text = ""
    pending_section: Optional[str] = None
    pending_start_char = 0
    pending_end_char = 0

    for block in blocks:
        block_text = block["text"]
        block_label = block["label"]
        block_start = block["start_char"]
        block_end = block["end_char"]

        # If this block starts a new section and we have pending text, flush pending first
        if block_label and pending_text:
            if len(pending_text) > HARD_MAX:
                sub_chunks = _split_long_chunk(
                    pending_text, pending_section,
                    pending_start_char, page_offsets,
                    chunk_index,
                )
                chunks.extend(sub_chunks)
                chunk_index += len(sub_chunks)
            else:
                p_start = _offset_to_page(pending_start_char, page_offsets)
                p_end = _offset_to_page(max(pending_start_char, pending_end_char - 1), page_offsets)
                chunks.append(Chunk(
                    text=pending_text,
                    section_label=pending_section,
                    page_start=p_start,
                    page_end=p_end,
                    chunk_index=chunk_index,
                ))
                chunk_index += 1
            pending_text = ""
            pending_section = None

        if pending_text:
            combined = pending_text + "\n\n" + block_text
        else:
            combined = block_text
            pending_start_char = block_start

        if len(combined) > TARGET_MAX and pending_text:
            # Flush pending first, then start new pending with this block
            if len(pending_text) > HARD_MAX:
                sub_chunks = _split_long_chunk(
                    pending_text, pending_section,
                    pending_start_char, page_offsets,
                    chunk_index,
                )
                chunks.extend(sub_chunks)
                chunk_index += len(sub_chunks)
            else:
                p_start = _offset_to_page(pending_start_char, page_offsets)
                p_end = _offset_to_page(max(pending_start_char, pending_end_char - 1), page_offsets)
                chunks.append(Chunk(
                    text=pending_text,
                    section_label=pending_section,
                    page_start=p_start,
                    page_end=p_end,
                    chunk_index=chunk_index,
                ))
                chunk_index += 1

            pending_text = block_text
            pending_section = block_label
            pending_start_char = block_start
            pending_end_char = block_end
        else:
            pending_text = combined
            if pending_section is None:
                pending_section = block_label
            pending_end_char = block_end

    # Flush remaining
    if pending_text:
        if len(pending_text) > HARD_MAX:
            sub_chunks = _split_long_chunk(
                pending_text, pending_section,
                pending_start_char, page_offsets,
                chunk_index,
            )
            chunks.extend(sub_chunks)
        else:
            p_start = _offset_to_page(pending_start_char, page_offsets)
            p_end = _offset_to_page(max(pending_start_char, pending_end_char - 1), page_offsets)
            chunks.append(Chunk(
                text=pending_text,
                section_label=pending_section,
                page_start=p_start,
                page_end=p_end,
                chunk_index=chunk_index,
            ))

    # Drop any chunk whose Devanagari ratio is above 20% if requested
    if drop_devanagari:
        chunks = [c for c in chunks if devanagari_ratio(c.text) <= 0.20]

    # Re-index chunks to ensure sequential 0-based indices
    for idx, c in enumerate(chunks):
        c.chunk_index = idx

    return chunks


def embedding_text(title: str, chunk: Chunk) -> str:
    """Build the text string sent to the embedder.

    Format: ``<title> | <section_label>\\n<text>``
    The stored chunk.text remains the verbatim cleaned text only.
    """
    parts = [title]
    if chunk.section_label:
        parts.append(chunk.section_label)
    prefix = " | ".join(parts)
    return f"{prefix}\n{chunk.text}"
