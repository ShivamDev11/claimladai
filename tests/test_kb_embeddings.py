"""
tests/test_kb_embeddings.py — Tests for embedders and cache.
"""
from __future__ import annotations

import math
from unittest.mock import MagicMock, patch

import pytest

from app.kb.embeddings import (
    EmbeddingCache,
    EmbeddingQuotaError,
    FakeEmbedder,
    GeminiEmbedder,
)


class TestFakeEmbedder:
    def test_deterministic(self):
        emb = FakeEmbedder()
        v1 = emb.embed_query("TEST QUERY TEXT")
        v2 = emb.embed_query("TEST QUERY TEXT")
        assert v1 == v2

    def test_dimension(self):
        emb = FakeEmbedder()
        v = emb.embed_query("TEST TEXT")
        assert len(v) == 64

    def test_l2_normalised(self):
        emb = FakeEmbedder()
        v = emb.embed_query("TEST NORMALISATION CHECK")
        norm = math.sqrt(sum(x * x for x in v))
        assert abs(norm - 1.0) < 1e-6

    def test_similar_texts_similar_vectors(self):
        """Texts sharing words should produce more similar vectors."""
        emb = FakeEmbedder()
        v_a = emb.embed_query("insurance claim rejection")
        v_b = emb.embed_query("insurance claim approval")
        v_c = emb.embed_query("quantum physics experiment")

        # Cosine similarity
        def cosine(a, b):
            dot = sum(x * y for x, y in zip(a, b))
            na = math.sqrt(sum(x * x for x in a))
            nb = math.sqrt(sum(x * x for x in b))
            return dot / (na * nb) if na * nb > 0 else 0

        sim_ab = cosine(v_a, v_b)
        sim_ac = cosine(v_a, v_c)
        assert sim_ab > sim_ac, "Texts sharing words should be more similar"

    def test_embed_documents(self):
        emb = FakeEmbedder()
        texts = ["TEST DOC ONE", "TEST DOC TWO", "TEST DOC THREE"]
        results = emb.embed_documents(texts)
        assert len(results) == 3
        assert all(len(v) == 64 for v in results)


class TestEmbeddingCache:
    def test_cache_roundtrip(self, tmp_path):
        cache = EmbeddingCache(tmp_path / "test_cache.sqlite")
        key = EmbeddingCache.cache_key("model", "task", "text")
        vec = [0.1, 0.2, 0.3]

        assert cache.get(key) is None
        cache.put(key, vec)
        result = cache.get(key)
        assert result == vec
        cache.close()

    def test_cache_key_deterministic(self):
        k1 = EmbeddingCache.cache_key("model", "task", "text")
        k2 = EmbeddingCache.cache_key("model", "task", "text")
        assert k1 == k2

    def test_different_inputs_different_keys(self):
        k1 = EmbeddingCache.cache_key("model-a", "task", "text")
        k2 = EmbeddingCache.cache_key("model-b", "task", "text")
        assert k1 != k2

    def test_cache_key_changes_with_dimensions(self):
        """Cache key must change when EMBED_DIMENSIONS changes."""
        k_none = EmbeddingCache.cache_key("model", "task", "text", dimensions=None)
        k_128 = EmbeddingCache.cache_key("model", "task", "text", dimensions=128)
        k_256 = EmbeddingCache.cache_key("model", "task", "text", dimensions=256)
        assert k_none != k_128
        assert k_128 != k_256
        assert k_none != k_256


class TestGeminiEmbedder:
    """Tests that mock the Gemini client to run offline."""

    def _make_mock_embedder(self, tmp_path, mock_vectors=None):
        """Create a GeminiEmbedder with a mocked google-genai client."""
        if mock_vectors is None:
            mock_vectors = [[0.1] * 10]

        # Mock the embedding result
        mock_embedding = MagicMock()
        mock_embedding.values = mock_vectors[0]

        mock_result = MagicMock()
        mock_result.embeddings = [
            MagicMock(values=v) for v in mock_vectors
        ]

        mock_client = MagicMock()
        mock_client.models.embed_content.return_value = mock_result

        cache = EmbeddingCache(tmp_path / "cache.sqlite")

        embedder = GeminiEmbedder.__new__(GeminiEmbedder)
        embedder._model_name = "test-model"
        embedder._batch_size = 32
        embedder._cache = cache
        embedder._dimension = None
        embedder._dimensions = None
        embedder._client = mock_client

        return embedder, mock_client, cache

    def test_cache_hit_no_api_call(self, tmp_path):
        """Cached vectors must not trigger an API call."""
        embedder, mock_client, cache = self._make_mock_embedder(tmp_path)

        # Pre-populate cache
        key = EmbeddingCache.cache_key("test-model", "RETRIEVAL_DOCUMENT", "TEST CACHED TEXT")
        cached_vec = [0.5] * 10
        cache.put(key, cached_vec)

        result = embedder.embed_documents(["TEST CACHED TEXT"])

        # API should NOT have been called
        mock_client.models.embed_content.assert_not_called()
        assert result == [cached_vec]

    def test_quota_error_not_retried(self, tmp_path):
        """429 / quota errors must not be retried."""
        embedder, mock_client, cache = self._make_mock_embedder(tmp_path)

        exc = Exception("Resource exhausted: 429 quota exceeded")
        exc.status_code = 429
        mock_client.models.embed_content.side_effect = exc

        with pytest.raises(EmbeddingQuotaError):
            embedder.embed_documents(["TEST QUOTA TEXT"])

        # Should have been called exactly once (no retry)
        assert mock_client.models.embed_content.call_count == 1

    def test_5xx_retried_twice(self, tmp_path):
        """5xx errors should be retried up to 2 times (3 total attempts)."""
        embedder, mock_client, cache = self._make_mock_embedder(tmp_path)

        exc = Exception("Internal server error")
        exc.status_code = 500

        mock_result = MagicMock()
        mock_result.embeddings = [MagicMock(values=[0.1] * 10)]

        # Fail twice, succeed on third
        mock_client.models.embed_content.side_effect = [exc, exc, mock_result]

        # Patch time.sleep to avoid actual delays
        with patch("app.kb.embeddings.time.sleep"):
            result = embedder.embed_documents(["TEST 5XX TEXT"])

        assert mock_client.models.embed_content.call_count == 3
        assert len(result) == 1

    def test_embedding_model_change_detected(self, tmp_path):
        """Changing EMBED_MODEL should be detected by the store."""
        from app.kb.store import EmbeddingModelMismatchError, VectorStore

        # Create store with model A
        store_a = VectorStore(
            kb_dir=tmp_path / "store_test",
            embed_model="model-a",
            embed_dimension=10,
        )

        # Try to open with model B → should fail
        with pytest.raises(EmbeddingModelMismatchError) as exc_info:
            VectorStore(
                kb_dir=tmp_path / "store_test",
                embed_model="model-b",
                embed_dimension=10,
            )
        assert "model-a" in str(exc_info.value)
        assert "model-b" in str(exc_info.value)
        assert "Run: python scripts/kb_ingest.py --rebuild" in str(exc_info.value)
