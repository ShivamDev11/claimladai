from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.kb.embeddings import EmbeddingQuotaError
from app.kb.kb import KBChunk, KBStats, KnowledgeBase
from app.reader.schemas import LetterResult, PolicyResult
from app.retriever import pack as pack_module
from app.retriever.pack import build_evidence_pack
from app.retriever.router import router


ROOT = Path(__file__).resolve().parents[1]


def _letter():
    return LetterResult(
        document_type="rejection_letter",
        language="English",
        insurer_name="TEST insurer",
        claim_number="TEST-CLAIM",
        policy_number="TEST-POLICY",
        rejection_category="pre_existing_disease",
        rejection_reason_verbatim="TEST RULE pre-existing waiting period",
        admission_date="2024-01-15",
        discharge_date="2024-01-17",
        letter_date="2024-02-01",
        clauses_cited_by_insurer=["Clause 4.2"],
    )


def _policy():
    return PolicyResult(
        policy_start_date="2023-01-15",
        waiting_periods=[{
            "type": "TEST RULE pre-existing",
            "duration": "9 months",
            "clause_ref": "4.2",
            "page": 2,
            "verbatim": "TEST RULE clause 4.2 waiting-period content",
        }],
        grievance_process={
            "verbatim": "8.1 TEST RULE grievance text",
            "page": 8,
        },
    )


def _chunk(chunk_id="chunk-1", text="TEST RULE pre-existing waiting period lasts 9 months"):
    return KBChunk(
        chunk_id=chunk_id,
        text=text,
        source_id="test-source",
        title="TEST RULE synthetic document",
        authority="TEST",
        doc_type="other",
        url="https://example.test/synthetic",
        page_start=1,
        page_end=1,
        section_label="TEST",
        effective_date="TEST",
    )


class _KB:
    def __init__(self, chunks=None, ready=True):
        self.chunks = list(chunks or [])
        self.ready = ready
        self._kb_dir = str(ROOT / "tests" / f"temporary-kb-{id(self)}")

    def all_chunks(self):
        return self.chunks

    def is_ready(self):
        return self.ready

    def stats(self):
        return KBStats(
            total_sources=1 if self.chunks else 0,
            total_chunks=len(self.chunks),
            per_source={},
            embed_model="TEST",
            embed_dimension=1,
            last_updated="test-updated",
        )

def test_full_pack_contains_policy_and_synthetic_regulatory_evidence():
    pack = build_evidence_pack(_letter(), _policy(), keyword_only=True, kb=_KB([_chunk()]))

    assert pack.case_id and len(pack.case_id) == 12
    assert pack.cited_clauses_status[0].found_in_policy
    assert pack.policy_evidence
    assert pack.regulatory_evidence[0].text.startswith("TEST RULE")
    assert pack.computed_facts["comparison_inputs_ready"] is True
    assert EvidencePackCheck(pack.model_dump(mode="json"))


def EvidencePackCheck(value):
    from app.retriever.schemas import EvidencePack

    EvidencePack.model_validate(value)
    return True


def test_embedding_quota_falls_back_to_keyword_only(monkeypatch):
    calls = []

    def retrieval(_kb, _queries, *, keyword_only=False):
        assert _kb is not None
        assert _queries
        calls.append(keyword_only)
        if not keyword_only:
            raise EmbeddingQuotaError("synthetic quota")
        return {
            "regulatory_evidence": [],
            "topics_found": [],
            "not_found_topics": [],
            "low_confidence_hits": [],
            "mode": "keyword_only",
        }

    monkeypatch.setattr(pack_module, "retrieve_regulatory_evidence", retrieval)
    pack = build_evidence_pack(_letter(), _policy(), kb=_KB())
    assert calls == [False, True]
    assert pack.mode == "keyword_only"
    assert "Embedding quota reached, used keyword search only" in pack.warnings


def test_empty_kb_requests_user_action():
    pack = build_evidence_pack(_letter(), _policy(), keyword_only=True, kb=_KB([], ready=False))
    assert pack.needs_user_action
    assert any("knowledge base" in warning.lower() for warning in pack.warnings)


def test_all_chunks_reads_verbatim_metadata_without_embedding(kb_settings):
    kb = KnowledgeBase(kb_settings)
    store = kb._get_read_store()
    assert kb.all_chunks() == []
    store._collection.upsert(
        ids=["TEST-RULE-1"],
        documents=["TEST RULE verbatim stored chunk"],
        embeddings=[[0.1, 0.2, 0.3]],
        metadatas=[{
            "source_id": "test-source",
            "title": "TEST RULE document",
            "authority": "TEST",
            "doc_type": "other",
            "url": "https://example.test/synthetic",
            "page_start": 3,
            "page_end": 4,
            "section_label": "TEST section",
            "effective_date": "TEST",
        }],
    )

    chunks = kb.all_chunks()
    assert len(chunks) == 1
    assert chunks[0].chunk_id == "TEST-RULE-1"
    assert chunks[0].text == "TEST RULE verbatim stored chunk"
    assert chunks[0].page_start == 3
    assert chunks[0].page_end == 4
    assert kb._embedder is None


def test_api_returns_pack_and_503_when_kb_is_not_ready(monkeypatch):
    app = FastAPI()
    app.include_router(router)
    monkeypatch.setattr("app.retriever.router._get_kb", lambda: _KB([_chunk()]))
    client = TestClient(app)
    response = client.post(
        "/retriever/evidence",
        json={
            "letter": _letter().model_dump(mode="json"),
            "policy": _policy().model_dump(mode="json"),
            "keyword_only": True,
        },
    )
    assert response.status_code == 200
    from app.retriever.schemas import EvidencePack
    EvidencePack.model_validate(response.json())

    monkeypatch.setattr("app.retriever.router._get_kb", lambda: _KB([], ready=False))
    response = client.post(
        "/retriever/evidence",
        json={"letter": _letter().model_dump(mode="json"), "policy": None},
    )
    assert response.status_code == 503
    assert "error" in response.json()


def test_existing_fake_samples_validate_when_available():
    letter_path = ROOT / "samples" / "fake_letter.json"
    policy_path = ROOT / "samples" / "fake_policy.json"
    if not letter_path.exists() or not policy_path.exists():
        pytest.skip("sample JSON files are absent")
    letter = LetterResult.model_validate(json.loads(letter_path.read_text(encoding="utf-8")))
    policy = PolicyResult.model_validate(json.loads(policy_path.read_text(encoding="utf-8")))
    pack = build_evidence_pack(letter, policy, keyword_only=True, kb=_KB())
    from app.retriever.schemas import EvidencePack
    EvidencePack.model_validate(pack.model_dump(mode="json"))
