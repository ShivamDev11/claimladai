"""
app/kb/store.py — Chroma vector store wrapper.

Persistent Chroma collection ``regulations`` with cosine distance.
Embeddings are computed externally and passed in directly.
"""
from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import chromadb

from app.kb.chunker import Chunk
from app.kb.sources import Source, category_for_doc_type

logger = logging.getLogger(__name__)

COLLECTION_NAME = "regulations"


class EmbeddingModelMismatchError(Exception):
    """Raised when EMBED_MODEL differs from the collection's model."""
    pass


@dataclass
class StoredChunk:
    """A chunk as stored / retrieved from the vector store."""
    id: str
    text: str
    score: float
    metadata: Dict[str, Any]


@dataclass
class StoredDocument:
    """A stored chunk read without loading or computing embeddings."""
    id: str
    text: str
    metadata: Dict[str, Any]


def _content_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _chunk_id(source_id: str, page_start: Optional[int], chunk_index: int, text: str) -> str:
    """Build chunk id: <source_id>:<page_start>:<chunk_index>:<first 8 of sha256(text)>"""
    ps = str(page_start) if page_start is not None else "0"
    text_hash = _content_sha256(text)[:8]
    return f"{source_id}:{ps}:{chunk_index}:{text_hash}"


def _safe_metadata(value: Any) -> Any:
    """Convert a value to a Chroma-safe metadata value.

    Chroma metadata cannot hold None or lists.
    """
    if value is None:
        return ""
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    return value


class VectorStore:
    """Wrapper around a Chroma persistent collection."""

    def __init__(
        self,
        kb_dir: str | Path,
        embed_model: str = "",
        embed_dimension: int = 0,
        rebuild: bool = False,
    ):
        self._kb_dir = Path(kb_dir)
        self._chroma_dir = self._kb_dir / "chroma"
        self._chroma_dir.mkdir(parents=True, exist_ok=True)

        self._embed_model = embed_model
        self._embed_dimension = embed_dimension

        self._client = chromadb.PersistentClient(path=str(self._chroma_dir))
        self._collection = self._get_or_create_collection(rebuild=rebuild)

    def _get_or_create_collection(self, rebuild: bool = False) -> chromadb.Collection:
        """Get or create the regulations collection.

        If rebuild=True, skips the mismatch check entirely: deletes the
        existing collection first, then creates a new one with the current
        model name and dimension.
        """
        existing_names = [c.name for c in self._client.list_collections()]

        if rebuild:
            if COLLECTION_NAME in existing_names:
                try:
                    self._client.delete_collection(name=COLLECTION_NAME)
                except Exception:
                    pass
            return self._client.create_collection(
                name=COLLECTION_NAME,
                metadata={
                    "hnsw:space": "cosine",
                    "embed_model": self._embed_model,
                    "embed_dimension": self._embed_dimension,
                },
            )

        if COLLECTION_NAME in existing_names:
            collection = self._client.get_collection(name=COLLECTION_NAME)
            meta = collection.metadata or {}
            stored_model = meta.get("embed_model", "")

            if stored_model and self._embed_model and stored_model != self._embed_model:
                raise EmbeddingModelMismatchError(
                    f"Collection was built with model '{stored_model}' but "
                    f"current model is '{self._embed_model}'. "
                    f"Run: python scripts/kb_ingest.py --rebuild"
                )
            self._backfill_knowledge_categories(collection)
            return collection

        return self._client.create_collection(
            name=COLLECTION_NAME,
            metadata={
                "hnsw:space": "cosine",
                "embed_model": self._embed_model,
                "embed_dimension": self._embed_dimension,
            },
        )

    @staticmethod
    def _backfill_knowledge_categories(collection: chromadb.Collection) -> None:
        """Add category metadata to legacy chunks without changing their content or vectors."""
        existing = collection.get(include=["metadatas"])
        ids = existing.get("ids") or []
        metadatas = existing.get("metadatas") or []
        update_ids: List[str] = []
        update_metadatas: List[Dict[str, Any]] = []

        for chunk_id, raw_metadata in zip(ids, metadatas):
            metadata = dict(raw_metadata or {})
            doc_type = str(metadata.get("doc_type") or "other")
            category = metadata.get("knowledge_category")
            if not category:
                metadata["knowledge_category"] = category_for_doc_type(doc_type)
                update_ids.append(chunk_id)
                update_metadatas.append(metadata)
            elif doc_type in ("policy_wording", "cis") and category != "insurer_policy":
                metadata["knowledge_category"] = "insurer_policy"
                update_ids.append(chunk_id)
                update_metadatas.append(metadata)

        if update_ids:
            collection.update(ids=update_ids, metadatas=update_metadatas)
            logger.info("Added knowledge categories to %d existing chunks", len(update_ids))

    def rebuild(self) -> None:
        """Delete and recreate the collection."""
        try:
            self._client.delete_collection(name=COLLECTION_NAME)
        except Exception:
            pass
        self._collection = self._client.create_collection(
            name=COLLECTION_NAME,
            metadata={
                "hnsw:space": "cosine",
                "embed_model": self._embed_model,
                "embed_dimension": self._embed_dimension,
            },
        )

    def add_chunks(
        self,
        source: Source,
        chunks: List[Chunk],
        embeddings: List[List[float]],
    ) -> None:
        """Add chunks with pre-computed embeddings to the store."""
        if not chunks:
            return

        now_iso = datetime.now(timezone.utc).isoformat()

        ids: List[str] = []
        documents: List[str] = []
        metadatas: List[Dict[str, Any]] = []

        for chunk, embedding in zip(chunks, embeddings):
            chunk_text = chunk.text
            cid = _chunk_id(source.id, chunk.page_start, chunk.chunk_index, chunk_text)
            ids.append(cid)
            documents.append(chunk_text)
            metadatas.append({
                "source_id": source.id,
                "title": source.title,
                "authority": source.authority,
                "doc_type": source.doc_type,
                "knowledge_category": source.knowledge_category,
                "url": source.url,
                "insurer": _safe_metadata(source.insurer),
                "product_name": _safe_metadata(source.product_name),
                "uin": _safe_metadata(source.uin),
                "publication_date": _safe_metadata(source.publication_date),
                "page_start": _safe_metadata(chunk.page_start),
                "page_end": _safe_metadata(chunk.page_end),
                "section_label": _safe_metadata(chunk.section_label),
                "effective_date": _safe_metadata(source.effective_date),
                "version": _safe_metadata(source.version),
                "document_status": _safe_metadata(source.document_status),
                "language": source.language,
                "topics": _safe_metadata(source.topics),
                "fetched_at": now_iso,
                "content_sha256": _content_sha256(chunk_text),
            })

        # Upsert in case of re-ingest
        self._collection.upsert(
            ids=ids,
            documents=documents,
            embeddings=embeddings,
            metadatas=metadatas,
        )

        # Update collection metadata with real measured dimension
        if embeddings and len(embeddings[0]) > 0:
            real_dim = len(embeddings[0])
            self._embed_dimension = real_dim
            try:
                new_meta = dict(self._collection.metadata or {})
                new_meta["embed_dimension"] = real_dim
                self._collection.modify(metadata=new_meta)
            except Exception as e:
                logger.debug(
                    "Could not update collection metadata (%s)", type(e).__name__
                )

        logger.info("[%s] stored %d chunks", source.id, len(chunks))

    def delete_source(self, source_id: str) -> int:
        """Delete all chunks for a source. Returns count deleted."""
        # Get existing chunks for this source
        try:
            results = self._collection.get(
                where={"source_id": source_id},
            )
            if results and results["ids"]:
                self._collection.delete(ids=results["ids"])
                count = len(results["ids"])
                logger.info("[%s] deleted %d old chunks", source_id, count)
                return count
        except Exception as e:
            logger.warning(
                "[%s] error deleting old chunks (%s)", source_id, type(e).__name__
            )
        return 0

    def search(
        self,
        query_embedding: List[float],
        k: int = 5,
        where: Optional[Dict[str, Any]] = None,
    ) -> List[StoredChunk]:
        """Search the collection by embedding vector."""
        try:
            count = self._collection.count()
        except Exception:
            count = 0

        if count == 0:
            return []

        # Chroma's k cannot exceed collection size
        effective_k = min(k, count)
        if effective_k <= 0:
            return []

        kwargs: Dict[str, Any] = {
            "query_embeddings": [query_embedding],
            "n_results": effective_k,
            "include": ["documents", "metadatas", "distances"],
        }
        if where:
            kwargs["where"] = where

        try:
            results = self._collection.query(**kwargs)
        except Exception as e:
            logger.error("Search failed (%s)", type(e).__name__)
            return []

        hits: List[StoredChunk] = []
        if results and results["ids"] and results["ids"][0]:
            for i, doc_id in enumerate(results["ids"][0]):
                # Chroma returns cosine distance; convert to similarity
                distance = results["distances"][0][i] if results["distances"] else 0.0
                similarity = 1.0 - distance  # cosine similarity
                hits.append(StoredChunk(
                    id=doc_id,
                    text=results["documents"][0][i] if results["documents"] else "",
                    score=similarity,
                    metadata=results["metadatas"][0][i] if results["metadatas"] else {},
                ))

        return hits

    def all_chunks(self) -> List[StoredDocument]:
        """Return every stored document and its metadata without embeddings."""
        results = self._collection.get(
            include=["documents", "metadatas"],
        )

        if not results or not results.get("ids"):
            return []

        documents = results.get("documents") or []
        metadatas = results.get("metadatas") or []
        chunks: List[StoredDocument] = []
        for index, chunk_id in enumerate(results["ids"]):
            text = documents[index] if index < len(documents) else ""
            metadata = metadatas[index] if index < len(metadatas) else {}
            chunks.append(StoredDocument(
                id=chunk_id,
                text=text or "",
                metadata=metadata or {},
            ))
        return chunks

    def count(self) -> int:
        """Return total chunk count."""
        try:
            return self._collection.count()
        except Exception:
            return 0

    def get_real_dimension(self) -> int:
        """Measure real embedding dimension from an actual stored vector, not a constant."""
        try:
            sample = self._collection.get(limit=1, include=["embeddings"])
            if sample and sample.get("embeddings") is not None and len(sample["embeddings"]) > 0:
                dim = len(sample["embeddings"][0])
                if dim > 0:
                    return dim
        except Exception as e:
            logger.debug(
                "Could not inspect stored vector dimension (%s)", type(e).__name__
            )
        meta = self._collection.metadata or {}
        return int(meta.get("embed_dimension") or self._embed_dimension or 0)

    def count_by_source(self) -> Dict[str, int]:
        """Return chunk counts per source_id."""
        counts: Dict[str, int] = {}
        try:
            all_data = self._collection.get(include=["metadatas"])
            if all_data and all_data["metadatas"]:
                for meta in all_data["metadatas"]:
                    sid = meta.get("source_id", "unknown")
                    counts[sid] = counts.get(sid, 0) + 1
        except Exception as e:
            logger.warning("Error counting by source (%s)", type(e).__name__)
        return counts

    def get_source_fetched_at(self) -> Dict[str, str]:
        """Return the latest fetched_at per source_id."""
        result: Dict[str, str] = {}
        try:
            all_data = self._collection.get(include=["metadatas"])
            if all_data and all_data["metadatas"]:
                for meta in all_data["metadatas"]:
                    sid = meta.get("source_id", "unknown")
                    fa = meta.get("fetched_at", "")
                    if fa and (sid not in result or fa > result[sid]):
                        result[sid] = fa
        except Exception:
            pass
        return result

    @property
    def collection_metadata(self) -> Dict[str, Any]:
        """Return collection metadata."""
        return dict(self._collection.metadata or {})

    def grep(
        self,
        query: str,
        source_id: Optional[str] = None,
        max_snippet_len: int = 200,
    ) -> List[Dict[str, Any]]:
        """Case-insensitive keyword search over stored chunk texts without embeddings."""
        if not query:
            return []

        kwargs: Dict[str, Any] = {
            "include": ["documents", "metadatas"],
        }
        if source_id:
            kwargs["where"] = {"source_id": source_id}

        try:
            results = self._collection.get(**kwargs)
        except Exception as e:
            logger.error("Grep failed (%s)", type(e).__name__)
            return []

        if not results or not results.get("documents"):
            return []

        documents = results["documents"]
        metadatas = results.get("metadatas") or [{}] * len(documents)

        query_lower = query.lower()
        q_len = len(query)
        matches: List[Dict[str, Any]] = []

        for doc, meta in zip(documents, metadatas):
            if not doc:
                continue
            doc_lower = doc.lower()
            if query_lower not in doc_lower:
                continue

            sid = meta.get("source_id", "")
            p_start = None
            if meta.get("page_start") is not None and meta.get("page_start") != "":
                try:
                    p_start = int(meta["page_start"])
                except (ValueError, TypeError):
                    p_start = None

            p_end = None
            if meta.get("page_end") is not None and meta.get("page_end") != "":
                try:
                    p_end = int(meta["page_end"])
                except (ValueError, TypeError):
                    p_end = None

            seen_snippets = set()
            pos = 0
            while True:
                idx = doc_lower.find(query_lower, pos)
                if idx == -1:
                    break

                pad = max(0, (max_snippet_len - q_len) // 2)
                start = max(0, idx - pad)
                end = min(len(doc), start + max_snippet_len)
                if end - start < max_snippet_len:
                    start = max(0, end - max_snippet_len)

                snippet = doc[start:end]
                if snippet not in seen_snippets:
                    seen_snippets.add(snippet)
                    matches.append({
                        "source_id": sid,
                        "page_start": p_start,
                        "page_end": p_end,
                        "snippet": snippet,
                        "match_index": idx,
                    })

                pos = idx + max(q_len, 1)

        return matches

