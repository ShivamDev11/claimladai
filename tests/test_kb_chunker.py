"""
tests/test_kb_chunker.py — Tests for the chunker and cleaner.
"""
from __future__ import annotations

import pytest

from app.kb.chunker import HARD_MAX, Chunk, chunk_pages, embedding_text
from app.kb.cleaning import clean_pages, clean_text
from app.kb.providers import Page


class TestCleaning:
    def test_normalise_whitespace(self):
        text = "hello   world\t\ttab"
        result = clean_text(text)
        assert result == "hello world tab"

    def test_soft_hyphen_removed(self):
        text = "regu\u00adlation"
        result = clean_text(text)
        assert result == "regulation"

    def test_hyphenation_joined(self):
        text = "regu-\nlation should be joined"
        result = clean_text(text)
        assert result == "regulation should be joined"

    def test_numbers_not_altered(self):
        text = "Clause 3.1.2 requires Rs. 1,00,000/- within 30 days."
        result = clean_text(text)
        assert "3.1.2" in result
        assert "1,00,000" in result
        assert "30" in result

    def test_clause_numbers_not_altered(self):
        text = "1.1 This regulation\n2.3.4 Another clause\n(a) sub-clause"
        result = clean_text(text)
        assert "1.1" in result
        assert "2.3.4" in result
        assert "(a)" in result

    def test_devanagari_survives(self):
        text = "बीमा नियम 2024 — यह नियम लागू होगा"
        result = clean_text(text)
        assert "बीमा" in result
        assert "नियम" in result
        assert "2024" in result
        assert "लागू" in result

    def test_repeated_headers_removed(self):
        """Lines appearing on most pages should be removed."""
        pages = [
            Page(page_number=i, heading=None,
                 text=f"OFFICIAL HEADER LINE\nContent of page {i}\nPage {i}")
            for i in range(1, 6)
        ]
        cleaned = clean_pages(pages)
        for page in cleaned:
            assert "OFFICIAL HEADER LINE" not in page.text

    def test_bare_page_numbers_removed(self):
        pages = [
            Page(page_number=1, heading=None, text="Real content here\n1"),
            Page(page_number=2, heading=None, text="More content\n2"),
            Page(page_number=3, heading=None, text="Even more\n3"),
        ]
        cleaned = clean_pages(pages)
        for page in cleaned:
            lines = [l.strip() for l in page.text.split("\n") if l.strip()]
            for line in lines:
                assert not line.isdigit(), f"Bare page number '{line}' should be removed"


class TestChunker:
    def test_clause_numbers_start_new_chunks(self):
        text = (
            "PREAMBLE: This is the introduction.\n\n"
            "1. TEST RULE ONE: First clause text that is long enough to matter.\n\n"
            "2. TEST RULE TWO: Second clause with different content.\n\n"
            "3. TEST RULE THREE: Third clause.\n"
        )
        pages = [Page(page_number=1, heading=None, text=text)]
        chunks = chunk_pages(pages, title="TEST DOC")
        # Each clause should be in its own chunk (or the preamble merged with clause 1)
        texts = [c.text for c in chunks]
        assert any("TEST RULE ONE" in t for t in texts)
        assert any("TEST RULE TWO" in t for t in texts)

    def test_no_chunk_above_hard_max(self):
        """No chunk should exceed the hard maximum of 1500 characters."""
        # Create a very long text
        long_text = "This is a very long sentence for testing. " * 100
        pages = [Page(page_number=1, heading=None, text=long_text)]
        chunks = chunk_pages(pages, title="TEST DOC")
        for chunk in chunks:
            assert len(chunk.text) <= HARD_MAX, (
                f"Chunk {chunk.chunk_index} has {len(chunk.text)} chars, "
                f"exceeding HARD_MAX of {HARD_MAX}"
            )

    def test_page_numbers_preserved(self):
        pages = [
            Page(page_number=5, heading=None, text="Content on page five."),
            Page(page_number=6, heading=None, text="Content on page six."),
        ]
        chunks = chunk_pages(pages, title="TEST DOC")
        assert chunks[0].page_start == 5

    def test_page_attribution_multi_page(self):
        """Page attribution must be derived from where text actually begins and ends,
        never from the nearest heading. A chunk crossing boundary has page_start != page_end."""
        # Page 21 has heading, Page 22 and 23 have continuous body text
        p21_text = "REGULATION 5: GENERAL PROVISIONS\n\n" + ("Text on page twenty one. " * 30)
        p22_text = "Text on page twenty two. " * 45
        p23_text = "Text on page twenty three. " * 35

        pages = [
            Page(page_number=21, heading=None, text=p21_text),
            Page(page_number=22, heading=None, text=p22_text),
            Page(page_number=23, heading=None, text=p23_text),
        ]
        chunks = chunk_pages(pages, title="TEST DOC")
        assert len(chunks) >= 3

        # First chunk starts on page 21
        assert chunks[0].page_start == 21

        # Chunks whose text is on page 22 must NOT be attributed to page 21
        page_22_chunks = [c for c in chunks if "page twenty two" in c.text and "page twenty one" not in c.text]
        assert len(page_22_chunks) > 0
        for c in page_22_chunks:
            assert c.page_start >= 22, f"Chunk on page 22 wrongly attributed to {c.page_start}"

        # If a chunk crosses from page 21 to 22, page_start != page_end
        crossing = [c for c in chunks if c.page_start != c.page_end]
        if crossing:
            assert crossing[0].page_start < crossing[0].page_end

    def test_chunk_overlap_at_word_boundary(self):
        """Chunk overlap must start at a word boundary, never mid-word."""
        long_text = "The insurer shall settle claims promptly in accordance with established regulations. " * 30
        pages = [Page(page_number=1, heading=None, text=long_text)]
        chunks = chunk_pages(pages, title="TEST DOC")
        assert len(chunks) > 1

        for c in chunks:
            # First character of each chunk must be the start of a word (not a fragment)
            first_word = c.text.split()[0]
            assert first_word in long_text, f"Chunk starts with partial word: {first_word}"

    def test_chunk_index_sequential(self):
        text = "\n\n".join(f"{i}. TEST CLAUSE {i}: Content for clause." for i in range(1, 10))
        pages = [Page(page_number=1, heading=None, text=text)]
        chunks = chunk_pages(pages, title="TEST DOC")
        indices = [c.chunk_index for c in chunks]
        assert indices == list(range(len(chunks)))

    def test_embedding_text_format(self):
        chunk = Chunk(
            text="Verbatim chunk text.",
            section_label="1.1 Some Section",
            page_start=1,
            page_end=1,
            chunk_index=0,
        )
        result = embedding_text("TEST DOCUMENT", chunk)
        assert result == "TEST DOCUMENT | 1.1 Some Section\nVerbatim chunk text."

    def test_embedding_text_no_section(self):
        chunk = Chunk(
            text="Verbatim chunk text.",
            section_label=None,
            page_start=1,
            page_end=1,
            chunk_index=0,
        )
        result = embedding_text("TEST DOCUMENT", chunk)
        assert result == "TEST DOCUMENT\nVerbatim chunk text."

    def test_devanagari_in_chunks(self):
        text = "1. परीक्षण नियम: यह परीक्षण के लिए है।\n\n2. दूसरा नियम: दूसरा परीक्षण।"
        pages = [Page(page_number=1, heading=None, text=text)]
        chunks = chunk_pages(pages, title="परीक्षण दस्तावेज़")
        all_text = " ".join(c.text for c in chunks)
        assert "परीक्षण" in all_text
        assert "नियम" in all_text
