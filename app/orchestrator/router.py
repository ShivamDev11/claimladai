"""API routes for agent-orchestrated investigations."""
from __future__ import annotations

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from app.orchestrator.schemas import (
    InvestigationEventsResponse,
    InvestigationResponse,
)
from app.orchestrator.service import (
    InvestigationNotFoundError,
    InvalidInvestigationStateError,
    ModuleExecutionError,
    orchestrator,
)
from app.config import settings
from app.reader.pdf_utils import UploadValidationError, validate_upload
from app.upload_utils import read_upload

router = APIRouter(prefix="/orchestrator", tags=["orchestrator"])


def _raise_if_unsupported_document(result: InvestigationResponse) -> None:
    if (
        result.status == "failed"
        and result.current_agent == "DOCUMENT_AGENT"
        and (result.next_action or "").startswith("Unsupported document type.")
    ):
        raise HTTPException(status_code=422, detail=result.next_action)


@router.post("/investigate", response_model=InvestigationResponse)
async def investigate(
    letter_file: UploadFile = File(...),
    policy_file: UploadFile | None = File(default=None),
):
    letter_bytes = await read_upload(letter_file)
    policy_bytes = await read_upload(policy_file) if policy_file is not None else None
    try:
        validate_upload(
            letter_bytes,
            letter_file.filename or "letter",
            max_size_bytes=settings.max_file_size_bytes,
        )
        if policy_bytes is not None and policy_file is not None:
            validate_upload(
                policy_bytes,
                policy_file.filename or "policy",
                max_size_bytes=settings.max_file_size_bytes,
            )
        result = orchestrator.investigate(
            letter_bytes,
            letter_file.filename or "letter",
            policy_bytes,
            policy_file.filename if policy_file is not None else None,
        )
        _raise_if_unsupported_document(result)
        return result
    except UploadValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get(
    "/investigations/{investigation_id}/events",
    response_model=InvestigationEventsResponse,
)
async def investigation_events(investigation_id: str):
    try:
        result = orchestrator.get(investigation_id)
    except InvestigationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return InvestigationEventsResponse(
        investigation_id=result.investigation_id,
        events=result.events,
    )


@router.get(
    "/investigations/{investigation_id}",
    response_model=InvestigationResponse,
)
async def investigation_status(investigation_id: str):
    try:
        return orchestrator.get(investigation_id)
    except InvestigationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(
    "/investigations/{investigation_id}/resume",
    response_model=InvestigationResponse,
)
async def resume_investigation(
    investigation_id: str,
    letter_file: UploadFile | None = File(default=None),
    policy_file: UploadFile | None = File(default=None),
    retry_failed_step: bool = Form(default=False),
):
    letter_bytes = await read_upload(letter_file) if letter_file is not None else None
    policy_bytes = await read_upload(policy_file) if policy_file is not None else None
    try:
        if letter_bytes is not None and letter_file is not None:
            validate_upload(
                letter_bytes,
                letter_file.filename or "letter",
                max_size_bytes=settings.max_file_size_bytes,
            )
        if policy_bytes is not None and policy_file is not None:
            validate_upload(
                policy_bytes,
                policy_file.filename or "policy",
                max_size_bytes=settings.max_file_size_bytes,
            )
        result = orchestrator.resume(
            investigation_id,
            letter_bytes=letter_bytes,
            letter_filename=letter_file.filename if letter_file is not None else None,
            policy_bytes=policy_bytes,
            policy_filename=policy_file.filename if policy_file is not None else None,
            retry_failed_step=retry_failed_step,
        )
        _raise_if_unsupported_document(result)
        return result
    except InvestigationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InvalidInvestigationStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except UploadValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post(
    "/investigations/{investigation_id}/generate-appeal",
    response_model=InvestigationResponse,
)
async def request_appeal(investigation_id: str):
    try:
        return orchestrator.generate_appeal(investigation_id, user_requested=True)
    except InvestigationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InvalidInvestigationStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ModuleExecutionError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
