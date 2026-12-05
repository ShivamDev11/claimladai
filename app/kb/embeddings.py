"""
app/kb/embeddings.py — Embedding providers with on-disk cache.

GeminiEmbedder: batch requests through google-genai with retry.
FakeEmbedder: deterministic hash-based vectors for offline dev/testing.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import sqlite3
import time
from pathlib import Path
from typing import List, Optional, Protocol

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Embedder interface
# ---------------------------------------------------------------------------

class Embedder(Protocol):
    """Common embedder interface."""
    @property
    def dimension(self) -> int: ...
    @property
    def model_name(self) -> str: ...
    def embed_documents(self, texts: List[str]) -> List[List[float]]: ...
    def embed_query(self, text: str) -> List[float]: ...


# ---------------------------------------------------------------------------
# Embedding cache (SQLite)
# ---------------------------------------------------------------------------

class EmbeddingCache:
    """On-disk cache keyed by sha256(model_name + task_type + text)."""

    def __init__(self, db_path: str | Path):
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self._db_path))
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS embeddings ("
            "  key TEXT PRIMARY KEY,"
            "  vector TEXT NOT NULL"
            ")"
        )
        self._conn.commit()

    @staticmethod
    def cache_key(
        model_name: str,
        task_type: str,
        text: str,
        dimensions: Optional[int] = None,
    ) -> str:
        dim_str = str(dimensions) if dimensions is not None else "default"
        raw = f"{model_name}:{task_type}:{dim_str}:{text}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def get(self, key: str) -> Optional[List[float]]:
        row = self._conn.execute(
            "SELECT vector FROM embeddings WHERE key = ?", (key,)
        ).fetchone()
        if row:
            return json.loads(row[0])
        return None

    def put(self, key: str, vector: List[float]) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO embeddings (key, vector) VALUES (?, ?)",
            (key, json.dumps(vector)),
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()


# ---------------------------------------------------------------------------
# Fake embedder (deterministic, hash-based)
# ---------------------------------------------------------------------------

FAKE_DIMENSION = 64


class FakeEmbedder:
    """Deterministic hash-based embedder for offline development and testing.

    - Dimension 64, L2-normalised.
    - Same text always gives the same vector.
    - Texts sharing words produce similar vectors (word-level accumulation).
    """

    def __init__(self, model_name: Optional[str] = None):
        self._dimension = FAKE_DIMENSION
        self._model = model_name or "fake-embedder"

    @property
    def dimension(self) -> int:
        return self._dimension

    @property
    def model_name(self) -> str:
        return self._model

    def _hash_vector(self, text: str) -> List[float]:
        """Generate a deterministic vector from text.

        Words contribute individually so overlapping texts get similar vectors.
        """
        vec = [0.0] * self._dimension
        words = text.lower().split()
        if not words:
            words = [text]  # fallback for empty-ish text
        for word in words:
            h = hashlib.sha256(word.encode("utf-8")).digest()
            for i in range(self._dimension):
                byte_val = h[i % len(h)]
                # Map 0–255 to -1..1
                vec[i] += (byte_val / 127.5) - 1.0

        # L2-normalise
        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 0:
            vec = [v / norm for v in vec]
        return vec

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        return [self._hash_vector(t) for t in texts]

    def embed_query(self, text: str) -> List[float]:
        return self._hash_vector(text)


# ---------------------------------------------------------------------------
# Gemini embedder
# ---------------------------------------------------------------------------

class EmbeddingQuotaError(Exception):
    """Raised when the embedding API returns a 429 / quota error."""
    pass


class GeminiEmbedder:
    """Embeddings via google-genai with batching, retry and caching.

    - Batch size configurable (default 32).
    - Retry up to 2 times on 5xx with waits 3 s, 8 s.
    - NEVER retry on 429 / quota errors.
    - On-disk cache: cached vectors never trigger an API call.
    - Never logs document text or the API key.
    """

    def __init__(
        self,
        model_name: str,
        api_key: str,
        cache: Optional[EmbeddingCache] = None,
        batch_size: int = 32,
        dimensions: Optional[int] = None,
    ):
        self._model_name = model_name
        self._batch_size = batch_size
        self._cache = cache
        self._dimensions = dimensions
        self._dimension: Optional[int] = dimensions

        # Lazy import to avoid import-time failures
        from google import genai
        self._client = genai.Client(api_key=api_key)

    @property
    def dimension(self) -> int:
        if self._dimension is None:
            raise RuntimeError(
                "Embedding dimension not yet known. "
                "Call embed_documents or embed_query first."
            )
        return self._dimension

    @property
    def model_name(self) -> str:
        return self._model_name

    def _call_api(self, texts: List[str], task_type: str) -> List[List[float]]:
        """Call the Gemini embedding API with retry on 5xx."""
        from google.genai import types

        retry_waits = [3, 8]
        last_exc: Optional[Exception] = None

        config_kwargs: dict = {"task_type": task_type}
        if self._dimensions is not None:
            config_kwargs["output_dimensionality"] = self._dimensions

        for attempt in range(len(retry_waits) + 1):
            try:
                result = self._client.models.embed_content(
                    model=self._model_name,
                    contents=texts,
                    config=types.EmbedContentConfig(**config_kwargs),
                )
                vectors = [list(emb.values) for emb in result.embeddings]
                if vectors and self._dimension is None:
                    self._dimension = len(vectors[0])
                return vectors

            except Exception as exc:
                exc_str = str(exc)
                status = getattr(exc, "status_code", None) or getattr(exc, "code", None)

                # Check for quota / rate-limit errors
                if status == 429 or "429" in exc_str or "quota" in exc_str.lower() or "rate" in exc_str.lower():
                    raise EmbeddingQuotaError(
                        "Embedding quota reached — resume later. "
                        "Already-cached vectors are safe. Run ingest again when quota resets."
                    ) from exc

                # Retry on 5xx
                is_5xx = (isinstance(status, int) and 500 <= status < 600) or "500" in exc_str or "503" in exc_str
                if is_5xx and attempt < len(retry_waits):
                    wait = retry_waits[attempt]
                    logger.warning(
                        "Embedding API 5xx error (attempt %d/%d), retrying in %ds",
                        attempt + 1, len(retry_waits) + 1, wait,
                    )
                    time.sleep(wait)
                    last_exc = exc
                    continue

                raise

        # Should not reach here, but just in case
        raise last_exc  # type: ignore[misc]

    def _embed_batch(self, texts: List[str], task_type: str) -> List[List[float]]:
        """Embed a batch, using cache where possible."""
        results: List[Optional[List[float]]] = [None] * len(texts)
        uncached_indices: List[int] = []
        uncached_texts: List[str] = []

        # Check cache
        dims = getattr(self, "_dimensions", None)
        if self._cache:
            for i, text in enumerate(texts):
                key = EmbeddingCache.cache_key(
                    self._model_name, task_type, text, dims
                )
                cached = self._cache.get(key)
                if cached is not None:
                    results[i] = cached
                    if self._dimension is None:
                        self._dimension = len(cached)
                else:
                    uncached_indices.append(i)
                    uncached_texts.append(text)
        else:
            uncached_indices = list(range(len(texts)))
            uncached_texts = list(texts)

        if not uncached_texts:
            return results  # type: ignore[return-value]

        # Call API for uncached texts
        vectors = self._call_api(uncached_texts, task_type)

        for idx, vec in zip(uncached_indices, vectors):
            results[idx] = vec
            if self._cache:
                key = EmbeddingCache.cache_key(
                    self._model_name, task_type, texts[idx], dims
                )
                self._cache.put(key, vec)

        return results  # type: ignore[return-value]

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        """Embed a list of document texts with batching."""
        if not texts:
            return []

        all_vectors: List[List[float]] = []
        total = len(texts)
        t0 = time.time()

        for start in range(0, total, self._batch_size):
            batch = texts[start : start + self._batch_size]
            vectors = self._embed_batch(batch, "RETRIEVAL_DOCUMENT")
            all_vectors.extend(vectors)

            # Small sleep between batches to be nice to the API
            if start + self._batch_size < total:
                time.sleep(0.1)

        elapsed = time.time() - t0
        logger.info("Embedded %d documents in %.1fs", total, elapsed)
        return all_vectors

    def embed_query(self, text: str) -> List[float]:
        """Embed a single query text."""
        results = self._embed_batch([text], "RETRIEVAL_QUERY")
        return results[0]


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def get_embedder(
    *,
    use_fake: bool = False,
    model_name: Optional[str] = None,
    api_key: Optional[str] = None,
    cache_dir: Optional[str | Path] = None,
    batch_size: int = 32,
    dimensions: Optional[int] = None,
) -> Embedder:
    """Create the appropriate embedder based on configuration."""
    if use_fake:
        return FakeEmbedder(model_name=model_name)

    if not model_name:
        raise RuntimeError("EMBED_MODEL is required when not using fake embeddings")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is required when not using fake embeddings")

    cache = None
    if cache_dir:
        cache = EmbeddingCache(Path(cache_dir) / "embed_cache.sqlite")

    return GeminiEmbedder(
        model_name=model_name,
        api_key=api_key,
        cache=cache,
        batch_size=batch_size,
        dimensions=dimensions,
    )
