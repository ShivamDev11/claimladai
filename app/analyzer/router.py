"""FastAPI endpoint for evidence-based claim analysis."""
from __future__ import annotations

import logging

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.analyzer.analyzer import (
    AnalyzerModelError,
    AnalyzerUnavailableError,
    analyze_evidence_pack,
)
from app.analyzer.schemas import AnalyzeRequest, ClaimAnalysis
from app.analyzer.validator import AnalysisOutputError

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/analyzer", tags=["analyzer"])


@router.post(
    "/analyze",
    response_model=ClaimAnalysis,
    summary="Analyze a Module 3 evidence pack",
    responses={
        422: {"description": "Invalid EvidencePack"},
        503: {"description": "Analyzer is unavailable"},
        502: {"description": "Gemini or model-output failure"},
    },
)
async def analyze_claim(request: AnalyzeRequest):
    try:
        return analyze_evidence_pack(request.evidence_pack)
    except AnalyzerUnavailableError as exc:
        return JSONResponse(status_code=503, content={"error": str(exc)})
    except AnalyzerModelError as exc:
        logger.warning("Analyzer model request failed (%s)", type(exc).__name__)
        return JSONResponse(status_code=502, content={"error": str(exc)})
    except AnalysisOutputError as exc:
        logger.warning("Analyzer output validation failed (%s)", type(exc).__name__)
        return JSONResponse(status_code=502, content={"error": str(exc)})
