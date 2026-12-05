from __future__ import annotations

from unittest.mock import Mock

from app.kb.kb import KBChunk, KBHit, KBStats
from app.retriever.hybrid import reciprocal_rank_fusion, retrieve_regulatory_evidence
from app.retriever.keyword_index import KeywordIndex


def _chunk(chunk_id: str, text: str) -> KBChunk:
    return KBChunk(
        chunk_id=chunk_id,
        text=text,
        source_id="test-source",
        title="TEST RULE synthetic source",
        authority="TEST",
        doc_type="other",
        url="https://example.test/synthetic",
        page_start=1,
        page_end=1,
        section_label="TEST",
        effective_date="TEST",
    )


class _KB:
    def __init__(self, chunks, vector_hits=()):
        self.chunks = list(chunks)
        self.vector_hits = list(vector_hits)
        self._kb_dir = "test-kb"
        self.embedder = Mock()

    def all_chunks(self):
        return self.chunks

    def stats(self):
        return KBStats(1, len(self.chunks), {}, "TEST", 1, "test-updated")

    def search(self, query, k=5):
        self.embedder.embed_query(query)
        return self.vector_hits[:k]


def test_bm25_ranks_exact_term_chunk_first():
    exact = _chunk("exact", "TEST RULE pre-existing waiting period information")
    other = _chunk("other", "TEST RULE unrelated synthetic content")
    index = KeywordIndex()
    index.rebuild([other, exact], "test-updated")

    results = index.search("pre-existing waiting period", k=2)
    assert results[0].chunk.chunk_id == "exact"


def test_reciprocal_rank_fusion_combines_rankings():
    scores = reciprocal_rank_fusion(["a", "b"], ["b", "c"])
    assert scores["b"] == 1 / 62 + 1 / 61
    assert scores["b"] > scores["a"]
    assert scores["a"] > scores["c"]


def test_keyword_only_does_not_call_embedder():
    chunk = _chunk("keyword", "TEST RULE pre-existing waiting period lasts 9 months")
    kb = _KB([chunk])
    index = KeywordIndex()
    index.rebuild([chunk], "test-updated")

    retrieve_regulatory_evidence(
        kb, [("pre_existing_waiting_period", "pre-existing waiting period")],
        keyword_only=True, keyword_index=index,
    )
    kb.embedder.embed_query.assert_not_called()


def test_answer_pattern_requires_concrete_value():
    chunk = _chunk("no-value", "TEST RULE pre-existing waiting period applies")
    vector_hit = KBHit(
        text=chunk.text, score=0.8, source_id=chunk.source_id, title=chunk.title,
        authority=chunk.authority, doc_type=chunk.doc_type, url=chunk.url,
        page_start=1, page_end=1, section_label=chunk.section_label,
        effective_date=chunk.effective_date,
    )
    kb = _KB([chunk], [vector_hit])
    index = KeywordIndex()
    index.rebuild([chunk], "test-updated")

    result = retrieve_regulatory_evidence(
        kb, [("pre_existing_waiting_period", "pre-existing waiting period")],
        keyword_index=index,
    )
    assert "pre_existing_waiting_period" not in result["topics_found"]
    assert result["not_found_topics"][0]["reason"] == (
        "No retrieved chunk contains a concrete value for this topic"
    )


def test_confidence_high_medium_and_low():
    high = _chunk("a-high", "TEST RULE pre-existing waiting period lasts 9 months")
    medium = _chunk("b-medium", "TEST RULE pre-existing waiting period lasts 8 months")
    low = _chunk("c-low", "TEST RULE unrelated synthetic text")
    vector_hits = [
        KBHit(
            text=chunk.text, score=0.8, source_id=chunk.source_id,
            title=chunk.title, authority=chunk.authority, doc_type=chunk.doc_type,
            url=chunk.url, page_start=1, page_end=1,
            section_label=chunk.section_label, effective_date=chunk.effective_date,
        )
        for chunk in (high, low)
    ]
    kb = _KB([high, medium, low], vector_hits)
    index = KeywordIndex()
    index.rebuild([high, medium, low], "test-updated")

    result = retrieve_regulatory_evidence(
        kb, [("pre_existing_waiting_period", "pre-existing waiting period")],
        keyword_index=index,
    )
    confidence_by_id = {
        hit.text: hit.confidence
        for hit in result["regulatory_evidence"] + result["low_confidence_hits"]
    }
    assert confidence_by_id[high.text] == "high"
    assert confidence_by_id[medium.text] == "medium"
    assert confidence_by_id[low.text] == "low"
