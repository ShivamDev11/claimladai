"""FastAPI endpoint for Module 5 appeal generation."""
from __future__ import annotations

import logging

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.appeal.appeal import (
    AppealInputError,
    AppealModelError,
    AppealOutputError,
    AppealUnavailableError,
    generate_appeal,
)
from app.appeal.schemas import GenerateAppealRequest, GeneratedAppeal

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/appeal", tags=["appeal"])


@router.post(
    "/generate",
    response_model=GeneratedAppeal,
    summary="Generate a review-required appeal draft",
    responses={
        422: {"description": "Invalid evidence, analysis, or source data"},
        503: {"description": "Appeal generator is unavailable"},
        502: {"description": "Gemini or model-output failure"},
    },
)
async def generate_appeal_draft(request: GenerateAppealRequest):
    try:
        return generate_appeal(
            request.evidence_pack,
            request.analysis,
            letter=request.letter,
            policy=request.policy,
        )
    except AppealUnavailableError as exc:
        return JSONResponse(status_code=503, content={"error": str(exc)})
    except AppealModelError as exc:
        logger.warning("Appeal model request failed (%s)", type(exc).__name__)
        return JSONResponse(status_code=502, content={"error": str(exc)})
    except AppealOutputError as exc:
        logger.warning("Appeal output validation failed (%s)", type(exc).__name__)
        return JSONResponse(status_code=502, content={"error": str(exc)})
    except AppealInputError as exc:
        logger.warning("Appeal input integrity check failed (%s)", type(exc).__name__)
        return JSONResponse(status_code=422, content={"error": str(exc)})
