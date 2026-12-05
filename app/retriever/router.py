"""FastAPI endpoint for evidence-pack retrieval."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.kb.kb import KnowledgeBase
from app.retriever.pack import build_evidence_pack
from app.retriever.schemas import EvidencePack, EvidenceRequest

router = APIRouter(prefix="/retriever", tags=["retriever"])
_kb: Optional[KnowledgeBase] = None


def _get_kb() -> KnowledgeBase:
    global _kb
    if _kb is None:
        _kb = KnowledgeBase()
    return _kb


@router.post(
    "/evidence",
    response_model=EvidencePack,
    summary="Build an evidence pack from a letter and optional policy",
)
async def retriever_evidence(request: EvidenceRequest):
    kb = _get_kb()
    if not kb.is_ready():
        return JSONResponse(
            status_code=503,
            content={
                "error": "Knowledge base has not been built yet. "
                         "Run 'python scripts/kb_ingest.py' first."
            },
        )
    return build_evidence_pack(
        request.letter,
        request.policy,
        keyword_only=request.keyword_only,
        kb=kb,
    )
