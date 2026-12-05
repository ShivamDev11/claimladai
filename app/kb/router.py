"""
app/kb/router.py — FastAPI router for Knowledge Base endpoints.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from app.kb.kb import KBHit, KBStats, KnowledgeBase

router = APIRouter(prefix="/kb", tags=["knowledge-base"])

# Lazy singleton — created on first request so import doesn't trigger settings
_kb: Optional[KnowledgeBase] = None


def _get_kb() -> KnowledgeBase:
    global _kb
    if _kb is None:
        _kb = KnowledgeBase()
    return _kb


@router.get("/stats")
async def kb_stats() -> Any:
    """Return knowledge base statistics."""
    kb = _get_kb()
    if not kb.is_ready():
        return JSONResponse(
            status_code=503,
            content={
                "error": "Knowledge base has not been built yet. "
                         "Run 'python scripts/kb_ingest.py' first."
            },
        )
    stats = kb.stats()
    return {
        "total_sources": stats.total_sources,
        "total_chunks": stats.total_chunks,
        "per_source": stats.per_source,
        "embed_model": stats.embed_model,
        "embed_dimension": stats.embed_dimension,
        "last_updated": stats.last_updated,
    }


@router.get("/search")
async def kb_search(
    q: str = Query(..., description="Search query"),
    k: int = Query(default=5, ge=1, le=50, description="Number of results"),
    authority: Optional[str] = Query(default=None, description="Filter by authority"),
    doc_type: Optional[str] = Query(default=None, description="Filter by doc_type"),
    knowledge_category: Optional[str] = Query(
        default=None, description="Filter by regulatory or insurer_policy"
    ),
    insurer: Optional[str] = Query(default=None, description="Filter by insurer"),
    product_name: Optional[str] = Query(default=None, description="Filter by product"),
    uin: Optional[str] = Query(default=None, description="Filter by policy UIN"),
) -> Any:
    """Search the knowledge base."""
    kb = _get_kb()
    if not kb.is_ready():
        return JSONResponse(
            status_code=503,
            content={
                "error": "Knowledge base has not been built yet. "
                         "Run 'python scripts/kb_ingest.py' first."
            },
        )

    filters: Dict[str, str] = {}
    if authority:
        filters["authority"] = authority
    if doc_type:
        filters["doc_type"] = doc_type
    if knowledge_category:
        filters["knowledge_category"] = knowledge_category
    if insurer:
        filters["insurer"] = insurer
    if product_name:
        filters["product_name"] = product_name
    if uin:
        filters["uin"] = uin

    hits = kb.search(q, k=k, filters=filters if filters else None)

    return {
        "query": q,
        "k": k,
        "results": [
            {
                "text": hit.text,
                "score": round(hit.score, 4),
                "source_id": hit.source_id,
                "title": hit.title,
                "authority": hit.authority,
                "doc_type": hit.doc_type,
                "knowledge_category": hit.knowledge_category,
                "url": hit.url,
                "insurer": hit.insurer,
                "product_name": hit.product_name,
                "uin": hit.uin,
                "publication_date": hit.publication_date,
                "page_start": hit.page_start,
                "page_end": hit.page_end,
                "pages": hit.pages,
                "section_label": hit.section_label,
                "effective_date": hit.effective_date,
                "version": hit.version,
                "document_status": hit.document_status,
            }
            for hit in hits
        ],
    }
