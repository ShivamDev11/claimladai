"""
app/kb/kb.py — KnowledgeBase class: ingest, search, stats.
"""
from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from app.kb.chunker import Chunk, chunk_pages, embedding_text
from app.kb.cleaning import clean_pages, devanagari_ratio
from app.kb.embeddings import Embedder, get_embedder
from app.kb.providers import get_provider
from app.kb.settings import KBSettings, get_kb_settings
from app.kb.sources import Source, load_sources
from app.kb.store import EmbeddingModelMismatchError, VectorStore

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data classes for reports
# ---------------------------------------------------------------------------

@dataclass
class SourceReport:
    source_id: str
    status: Literal["ingested", "skipped", "failed"]
    pages: int = 0
    chunks: int = 0
    error: Optional[str] = None
    pages_skipped_non_english: int = 0


@dataclass
class IngestReport:
    sources: List[SourceReport] = field(default_factory=list)
    total_pages: int = 0
    total_chunks: int = 0
    embed_model: str = ""
    is_fake: bool = False

    def add(self, report: SourceReport) -> None:
        self.sources.append(report)
        self.total_pages += report.pages
        self.total_chunks += report.chunks


def format_pages(page_start: Optional[int], page_end: Optional[int]) -> str:
    """Format page range.

    Returns "Pages X-Y" when page_start != page_end, otherwise "Page X".
    """
    if page_start is None:
        if page_end is not None:
            return f"Page {page_end}"
        return "Page unknown"
    if page_end is not None and page_start != page_end:
        return f"Pages {page_start}-{page_end}"
    return f"Page {page_start}"


@dataclass
class KBHit:
    text: str
    score: float
    source_id: str
    title: str
    authority: str
    doc_type: str
    url: str
    page_start: Optional[int]
    page_end: Optional[int]
    section_label: Optional[str]
    effective_date: Optional[str]
    pages: str = ""
    knowledge_category: str = "regulatory"
    insurer: Optional[str] = None
    product_name: Optional[str] = None
    uin: Optional[str] = None
    publication_date: Optional[str] = None
    version: Optional[str] = None
    document_status: Optional[str] = None

    def __post_init__(self) -> None:
        if not self.pages:
            self.pages = format_pages(self.page_start, self.page_end)


@dataclass
class KBChunk:
    chunk_id: str
    text: str
    source_id: str
    title: str
    authority: str
    doc_type: str
    url: str
    page_start: Optional[int]
    page_end: Optional[int]
    section_label: Optional[str]
    effective_date: Optional[str]
    knowledge_category: str = "regulatory"
    insurer: Optional[str] = None
    product_name: Optional[str] = None
    uin: Optional[str] = None
    publication_date: Optional[str] = None
    version: Optional[str] = None
    document_status: Optional[str] = None


@dataclass
class KBGrepMatch:
    source_id: str
    page_start: Optional[int]
    page_end: Optional[int]
    snippet: str
    match_index: int = 0
    pages: str = ""

    def __post_init__(self) -> None:
        if not self.pages:
            self.pages = format_pages(self.page_start, self.page_end)



@dataclass
class KBStats:
    total_sources: int
    total_chunks: int
    per_source: Dict[str, Dict[str, Any]]
    embed_model: str
    embed_dimension: int
    last_updated: Optional[str] = None


# ---------------------------------------------------------------------------
# Content hashing for change detection
# ---------------------------------------------------------------------------

def _content_hash(pages_text: str) -> str:
    return hashlib.sha256(pages_text.encode("utf-8")).hexdigest()


def _load_hash_manifest(kb_dir: Path) -> Dict[str, str]:
    """Load source content hashes from manifest."""
    manifest_path = kb_dir / "manifest.json"
    if manifest_path.exists():
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            return data.get("content_hashes", {})
        except Exception:
            pass
    return {}


# ---------------------------------------------------------------------------
# KnowledgeBase
# ---------------------------------------------------------------------------

class KnowledgeBase:
    """Main KB interface: ingest, search, stats."""

    def __init__(self, settings: Optional[KBSettings] = None):
        self._settings = settings or get_kb_settings()
        self._kb_dir = Path(self._settings.kb_dir)
        self._kb_dir.mkdir(parents=True, exist_ok=True)

        self._embedder: Optional[Embedder] = None
        self._store: Optional[VectorStore] = None

    def _get_embedder(self) -> Embedder:
        if self._embedder is None:
            self._embedder = get_embedder(
                use_fake=self._settings.use_fake_embeddings,
                model_name=self._settings.embed_model,
                api_key=self._settings.gemini_api_key,
                cache_dir=self._kb_dir,
                batch_size=self._settings.embed_batch_size,
                dimensions=self._settings.embed_dimensions,
            )
        return self._embedder

    def _get_read_store(self) -> VectorStore:
        """Get or create vector store for read-only access (no embedder required)."""
        if self._store is not None:
            return self._store
        self._store = VectorStore(
            kb_dir=self._kb_dir,
            embed_model="",
            embed_dimension=0,
            rebuild=False,
        )
        return self._store

    def _get_store(self, *, rebuild: bool = False) -> VectorStore:
        if self._store is None or rebuild:
            embedder = self._get_embedder()
            # For dimension: FakeEmbedder knows it immediately,
            # GeminiEmbedder may not know until first call
            try:
                dim = embedder.dimension
            except RuntimeError:
                dim = 0  # will be updated after first embedding

            self._store = VectorStore(
                kb_dir=self._kb_dir,
                embed_model=embedder.model_name,
                embed_dimension=dim,
                rebuild=rebuild,
            )
        return self._store

    def ingest(
        self,
        source_ids: Optional[List[str]] = None,
        force: bool = False,
        rebuild: bool = False,
        sources_yaml: Optional[str] = None,
    ) -> IngestReport:
        """Ingest sources into the knowledge base.

        Parameters
        ----------
        source_ids : ingest only these sources (None = all)
        force : re-ingest even if content hash unchanged
        rebuild : wipe the collection first
        sources_yaml : path to sources.yaml (default: data/sources.yaml)
        """
        report = IngestReport()
        embedder = self._get_embedder()
        report.embed_model = embedder.model_name
        report.is_fake = self._settings.use_fake_embeddings

        if rebuild:
            force = True

        # Load sources
        yaml_path = sources_yaml or "data/sources.yaml"
        try:
            all_sources = load_sources(yaml_path, settings=self._settings)
        except Exception as e:
            logger.error("Failed to load sources: %s", e)
            report.add(SourceReport(
                source_id="<sources.yaml>",
                status="failed",
                error=str(e),
            ))
            return report

        # Filter if specific source_ids requested
        if source_ids:
            sources = [s for s in all_sources if s.id in source_ids]
            missing = set(source_ids) - {s.id for s in sources}
            for mid in missing:
                report.add(SourceReport(
                    source_id=mid,
                    status="failed",
                    error=f"Source '{mid}' not found in sources.yaml",
                ))
        else:
            sources = all_sources

        if not sources and not report.sources:
            logger.info("No sources to ingest")
            return report

        # Init store
        try:
            store = self._get_store(rebuild=rebuild)
        except EmbeddingModelMismatchError as e:
            report.add(SourceReport(
                source_id="<store>",
                status="failed",
                error=str(e),
            ))
            return report

        # Load existing content hashes
        hash_manifest = {} if rebuild else _load_hash_manifest(self._kb_dir)
        new_hashes = dict(hash_manifest)

        # Process each source
        for source in sources:
            try:
                self._ingest_source(source, store, report, hash_manifest, new_hashes, force)
            except Exception as e:
                logger.error("[%s] ingest failed: %s", source.id, e)
                report.add(SourceReport(
                    source_id=source.id,
                    status="failed",
                    error=str(e),
                ))

        # Write manifest
        self._write_manifest(store, new_hashes)

        return report

    def _ingest_source(
        self,
        source: Source,
        store: VectorStore,
        report: IngestReport,
        old_hashes: Dict[str, str],
        new_hashes: Dict[str, str],
        force: bool,
    ) -> None:
        """Ingest a single source."""
        logger.info("[%s] fetching...", source.id)

        # Fetch
        provider = get_provider(
            source,
            olostep_api_key=self._settings.olostep_api_key,
            raw_dir="data/raw",
        )
        raw_pages = provider.fetch(source)

        # Language filtering: for sources with language "en" (or languages_to_keep without 'hi'),
        # skip any page whose text is mostly Devanagari (> 20% of letters)
        filter_hindi = "hi" not in source.languages_to_keep and "en" in source.languages_to_keep
        filtered_pages = []
        pages_skipped_non_english = 0

        for p in raw_pages:
            if filter_hindi and devanagari_ratio(p.text) > 0.20:
                pages_skipped_non_english += 1
                continue
            filtered_pages.append(p)

        if pages_skipped_non_english > 0:
            logger.info("[%s] skipped %d pages as non-English", source.id, pages_skipped_non_english)

        # Clean
        pages = clean_pages(filtered_pages)

        if not pages:
            report.add(SourceReport(
                source_id=source.id,
                status="failed",
                error="No text content after cleaning and language filtering",
                pages_skipped_non_english=pages_skipped_non_english,
            ))
            return

        # Check content hash for change detection
        all_text = "\n\n".join(p.text for p in pages)
        content_hash = _content_hash(all_text)

        if not force and old_hashes.get(source.id) == content_hash:
            logger.info("[%s] unchanged, skipping", source.id)
            report.add(SourceReport(
                source_id=source.id,
                status="skipped",
                pages=len(pages),
                pages_skipped_non_english=pages_skipped_non_english,
            ))
            new_hashes[source.id] = content_hash
            return

        # Chunk (drop chunks with > 20% Devanagari ratio if filtering Hindi)
        chunks = chunk_pages(pages, title=source.title, drop_devanagari=filter_hindi)
        if not chunks:
            report.add(SourceReport(
                source_id=source.id,
                status="failed",
                error="No chunks produced after language filtering",
                pages_skipped_non_english=pages_skipped_non_english,
            ))
            return

        # Embed
        embedder = self._get_embedder()
        embed_texts = [embedding_text(source.title, c) for c in chunks]
        embeddings = embedder.embed_documents(embed_texts)

        # Delete old chunks first (so no stale data remains)
        store.delete_source(source.id)

        # Store
        store.add_chunks(source, chunks, embeddings)

        new_hashes[source.id] = content_hash

        report.add(SourceReport(
            source_id=source.id,
            status="ingested",
            pages=len(pages),
            chunks=len(chunks),
            pages_skipped_non_english=pages_skipped_non_english,
        ))
        logger.info("[%s] ingested: %d pages, %d chunks", source.id, len(pages), len(chunks))

    def search(
        self,
        query: str,
        k: int = 5,
        filters: Optional[Dict[str, Any]] = None,
    ) -> List[KBHit]:
        """Search the knowledge base.

        Returns an empty list if the KB is empty.  Never crashes.
        """
        try:
            store = self._get_store()
        except Exception as e:
            logger.error("Cannot open store: %s", e)
            return []

        if store.count() == 0:
            return []

        embedder = self._get_embedder()
        query_vec = embedder.embed_query(query)

        # Build where clause from filters
        where: Optional[Dict[str, Any]] = None
        if filters:
            conditions = []
            for key, value in filters.items():
                if not value:
                    continue
                if key == "topic":
                    # Topics are stored as comma-separated string
                    conditions.append({"topics": {"$contains": value}})
                elif key in (
                    "authority",
                    "doc_type",
                    "source_id",
                    "knowledge_category",
                    "insurer",
                    "product_name",
                    "uin",
                ):
                    conditions.append({key: value})
                elif key == "source_ids" and value:
                    conditions.append({"source_id": {"$in": list(value)}})
                elif key == "doc_type_exclude":
                    excluded_values = value if isinstance(value, (list, tuple, set)) else [value]
                    conditions.extend(
                        {"doc_type": {"$ne": excluded}}
                        for excluded in excluded_values
                        if excluded
                    )
            if len(conditions) == 1:
                where = conditions[0]
            elif len(conditions) > 1:
                where = {"$and": conditions}

        stored = store.search(query_vec, k=k, where=where)

        hits: List[KBHit] = []
        for sc in stored:
            meta = sc.metadata
            hits.append(KBHit(
                text=sc.text,
                score=sc.score,
                source_id=meta.get("source_id", ""),
                title=meta.get("title", ""),
                authority=meta.get("authority", ""),
                doc_type=meta.get("doc_type", ""),
                url=meta.get("url", ""),
                page_start=int(meta["page_start"]) if meta.get("page_start") else None,
                page_end=int(meta["page_end"]) if meta.get("page_end") else None,
                section_label=meta.get("section_label") or None,
                effective_date=meta.get("effective_date") or None,
                knowledge_category=meta.get("knowledge_category", "regulatory"),
                insurer=meta.get("insurer") or None,
                product_name=meta.get("product_name") or None,
                uin=meta.get("uin") or None,
                publication_date=meta.get("publication_date") or None,
                version=meta.get("version") or None,
                document_status=meta.get("document_status") or None,
            ))

        return hits

    def search_category(
        self,
        query: str,
        *,
        knowledge_category: str,
        k: int = 5,
        source_id: Optional[str] = None,
        source_ids: Optional[set[str]] = None,
        doc_type: Optional[str] = None,
        excluded_doc_types: Optional[set[str]] = None,
    ) -> List[KBHit]:
        """Search within one KB category and optional source/document type."""
        filters: Dict[str, Any] = {"knowledge_category": knowledge_category}
        if source_id:
            filters["source_id"] = source_id
        elif source_ids:
            filters["source_ids"] = source_ids
        if doc_type:
            filters["doc_type"] = doc_type
        if excluded_doc_types:
            filters["doc_type_exclude"] = list(excluded_doc_types)
        return self.search(query, k=k, filters=filters)

    def stats(self) -> KBStats:
        """Return KB statistics."""
        try:
            store = self._get_store()
        except Exception:
            return KBStats(
                total_sources=0,
                total_chunks=0,
                per_source={},
                embed_model=self._settings.embed_model or "unknown",
                embed_dimension=0,
            )

        counts = store.count_by_source()
        fetched_at = store.get_source_fetched_at()
        col_meta = store.collection_metadata
        real_dim = store.get_real_dimension()

        per_source: Dict[str, Dict[str, Any]] = {}
        for sid, count in counts.items():
            per_source[sid] = {
                "chunks": count,
                "fetched_at": fetched_at.get(sid, ""),
            }

        # Read manifest for last_updated
        manifest_path = self._kb_dir / "manifest.json"
        last_updated = None
        if manifest_path.exists():
            try:
                data = json.loads(manifest_path.read_text(encoding="utf-8"))
                last_updated = data.get("last_updated")
            except Exception:
                pass

        return KBStats(
            total_sources=len(counts),
            total_chunks=store.count(),
            per_source=per_source,
            embed_model=col_meta.get("embed_model", self._settings.embed_model or "unknown"),
            embed_dimension=real_dim,
            last_updated=last_updated,
        )

    def _write_manifest(self, store: VectorStore, content_hashes: Dict[str, str]) -> None:
        """Write manifest.json with stats and content hashes."""
        counts = store.count_by_source()
        fetched_at = store.get_source_fetched_at()
        col_meta = store.collection_metadata
        real_dim = store.get_real_dimension()

        per_source: Dict[str, Dict[str, Any]] = {}
        for sid, count in counts.items():
            per_source[sid] = {
                "chunks": count,
                "fetched_at": fetched_at.get(sid, ""),
            }

        manifest = {
            "last_updated": datetime.now(timezone.utc).isoformat(),
            "total_sources": len(counts),
            "total_chunks": store.count(),
            "embed_model": col_meta.get("embed_model", ""),
            "embed_dimension": real_dim,
            "per_source": per_source,
            "content_hashes": content_hashes,
        }

        manifest_path = self._kb_dir / "manifest.json"
        manifest_path.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        logger.info("Wrote manifest to %s", manifest_path)

    def is_ready(self) -> bool:
        """Return True if the KB has been built (has at least one chunk)."""
        try:
            store = self._get_read_store()
            return store.count() > 0
        except Exception:
            return False

    def all_chunks(self) -> List[KBChunk]:
        """Return all stored chunks without making embedding calls."""
        chunks = self._get_read_store().all_chunks()

        def optional_page(value: Any) -> Optional[int]:
            if value is None or value == "":
                return None
            try:
                return int(value)
            except (TypeError, ValueError):
                return None

        return [
            KBChunk(
                chunk_id=chunk.id,
                text=chunk.text,
                source_id=chunk.metadata.get("source_id", ""),
                title=chunk.metadata.get("title", ""),
                authority=chunk.metadata.get("authority", ""),
                doc_type=chunk.metadata.get("doc_type", ""),
                url=chunk.metadata.get("url", ""),
                page_start=optional_page(chunk.metadata.get("page_start")),
                page_end=optional_page(chunk.metadata.get("page_end")),
                section_label=chunk.metadata.get("section_label") or None,
                effective_date=chunk.metadata.get("effective_date") or None,
                knowledge_category=chunk.metadata.get("knowledge_category", "regulatory"),
                insurer=chunk.metadata.get("insurer") or None,
                product_name=chunk.metadata.get("product_name") or None,
                uin=chunk.metadata.get("uin") or None,
                publication_date=chunk.metadata.get("publication_date") or None,
                version=chunk.metadata.get("version") or None,
                document_status=chunk.metadata.get("document_status") or None,
            )
            for chunk in chunks
        ]

    def grep(
        self,
        query: str,
        source_id: Optional[str] = None,
        max_snippet_len: int = 200,
    ) -> List[KBGrepMatch]:
        """Case-insensitive keyword search over stored chunk texts.

        No embedding calls are made.
        Returns a list of KBGrepMatch objects with source, pages, and a
        200-character snippet around each match.
        """
        try:
            store = self._get_read_store()
        except Exception as e:
            logger.error("Cannot open store for grep: %s", e)
            return []

        if store.count() == 0 or not query:
            return []

        raw_matches = store.grep(
            query=query,
            source_id=source_id,
            max_snippet_len=max_snippet_len,
        )

        return [
            KBGrepMatch(
                source_id=rm["source_id"],
                page_start=rm["page_start"],
                page_end=rm["page_end"],
                snippet=rm["snippet"],
                match_index=rm.get("match_index", 0),
            )
            for rm in raw_matches
        ]

