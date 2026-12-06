"""
app/main.py — FastAPI application for ClaimLadai Module 1: Document Reader.
"""
from __future__ import annotations

import logging

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.reader.extractor import (
    extract_case_document,
    extract_letter,
    extract_policy,
)
from app.reader.pdf_utils import UploadValidationError
from app.reader.schemas import (
    ErrorResult,
    HistoricalAwardResult,
    LetterResult,
    PolicyResult,
)
from app.kb.router import router as kb_router
from app.retriever.router import router as retriever_router
from app.analyzer.router import router as analyzer_router
from app.appeal.router import router as appeal_router
from app.orchestrator.router import router as orchestrator_router
from app.upload_utils import read_upload as _read_upload

# ---------------------------------------------------------------------------
# Logging setup — never log document content or API keys
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------
app = FastAPI(
    title="ClaimLadai",
    description=(
        "Module 1: Document Reader — extracts structured data from rejection letters "
        "and policy documents.\n"
        "Module 2: Knowledge Base — searchable index of official insurance regulations.\n"
        "Module 3: Retriever — returns policy clauses, official text, and computed facts.\n"
        "Module 4: Analyzer — produces preliminary analysis grounded in the evidence pack."
        "\nModule 5: Appeal Generator — prepares a source-grounded draft requiring policyholder review."
        "\nAgent Orchestrator — routes between existing modules and pauses for missing or conflicting information."
    ),
    version="0.2.0",
    # Disable default /docs and /redoc — both load assets from a CDN which
    # causes a blank "Loading…" page when the CDN is slow or blocked.
    # Use /ui instead (see route below) — it has zero external dependencies.
    docs_url=None,
    redoc_url=None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip().rstrip("/")
        for origin in settings.frontend_origins.split(",")
        if origin.strip().rstrip("/")
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)


# ---------------------------------------------------------------------------
# Global exception handler
# ---------------------------------------------------------------------------

@app.exception_handler(Exception)
async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    exc_class = type(exc).__name__
    # Avoid exception messages and tracebacks, which may contain source content.
    logger.error(
        "Unhandled exception %s on %s %s",
        exc_class,
        request.method,
        request.url.path,
    )
    return JSONResponse(
        status_code=500,
        content={"error": f"Internal server error ({exc_class})", "needs_user_action": False},
    )


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/health", tags=["meta"])
async def health():
    return {"status": "ok", "module": "reader"}


# Minimal no-CDN HTML UI for trying the API when /docs CDN assets are blocked
@app.get("/ui", include_in_schema=False)
async def simple_ui() -> HTMLResponse:
    html = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>ClaimLadai — Document Reader</title>
<style>
  body{font-family:sans-serif;max-width:700px;margin:40px auto;padding:0 16px;background:#f9fafb}
  h1{color:#1a6b2a}h2{color:#2d5a27;margin-top:2rem}
  label{display:block;margin:.5rem 0 .2rem;font-weight:600}
  input[type=file]{width:100%;padding:.4rem;border:1px solid #ccc;border-radius:4px}
  button{margin-top:.8rem;padding:.5rem 1.4rem;background:#2d7d4f;color:#fff;border:none;border-radius:4px;cursor:pointer;font-size:1rem}
  button:hover{background:#1a5c38}
  pre{background:#111;color:#9effa0;padding:1rem;border-radius:6px;overflow:auto;white-space:pre-wrap;font-size:.85rem}
  .error{color:#c0392b}
  .status{font-size:.9rem;color:#555;margin:.4rem 0}
</style>
</head>
<body>
<h1>ClaimLadai — Document Reader</h1>
<p>Upload a PDF, JPG or PNG (max 10 MB). All data must be synthetic.</p>

<h2>Rejection Letter</h2>
<label for="letterFile">File:</label>
<input type="file" id="letterFile" accept=".pdf,.jpg,.jpeg,.png"/>
<button onclick="upload('letter')">Extract Letter</button>
<p class="status" id="letterStatus"></p>
<pre id="letterOut">— result will appear here —</pre>

<h2>Policy Document</h2>
<label for="policyFile">File:</label>
<input type="file" id="policyFile" accept=".pdf,.jpg,.jpeg,.png"/>
<button onclick="upload('policy')">Extract Policy</button>
<p class="status" id="policyStatus"></p>
<pre id="policyOut">— result will appear here —</pre>

<h2>Health Check</h2>
<button onclick="health()">GET /health</button>
<pre id="healthOut"></pre>

<script>
async function upload(type) {
  const fileEl = document.getElementById(type + 'File');
  const statusEl = document.getElementById(type + 'Status');
  const outEl = document.getElementById(type + 'Out');
  if (!fileEl.files.length) { statusEl.textContent = 'Please select a file first.'; return; }
  const fd = new FormData();
  fd.append('file', fileEl.files[0]);
  statusEl.textContent = 'Uploading and processing… (may take 10–30 s)';
  outEl.textContent = '…';
  outEl.className = '';
  try {
    const r = await fetch('/reader/' + type, {method:'POST', body: fd});
    const data = await r.json();
    outEl.textContent = JSON.stringify(data, null, 2);
    if (!r.ok) outEl.className = 'error';
    statusEl.textContent = 'Done — HTTP ' + r.status;
  } catch(e) {
    outEl.textContent = String(e);
    outEl.className = 'error';
    statusEl.textContent = 'Request failed.';
  }
}
async function health() {
  const el = document.getElementById('healthOut');
  try {
    const r = await fetch('/health');
    el.textContent = JSON.stringify(await r.json(), null, 2);
  } catch(e) { el.textContent = String(e); }
}
</script>
</body>
</html>"""
    return HTMLResponse(html)


@app.post(
    "/reader/letter",
    response_model=LetterResult,
    tags=["reader"],
    summary="Extract data from a rejection letter (PDF, JPG, PNG)",
    responses={
        422: {"model": ErrorResult, "description": "Invalid file or unsupported document type"},
        502: {"model": ErrorResult, "description": "LLM service error"},
    },
)
async def reader_letter(file: UploadFile = File(...)):
    file_bytes = await _read_upload(file)
    filename = file.filename or "upload"

    try:
        result = extract_letter(file_bytes, filename)
    except UploadValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail={"error": str(exc), "needs_user_action": True},
        )

    if isinstance(result, ErrorResult):
        if result.error.startswith("Unsupported document type."):
            raise HTTPException(status_code=422, detail=result.model_dump())
        # Determine if LLM error / quota error (502) or parse error (500)
        if "LLM provider error" in result.error or "Gemini quota reached" in result.error:
            raise HTTPException(
                status_code=502,
                detail=result.model_dump(),
            )
        raise HTTPException(
            status_code=500,
            detail=result.model_dump(),
        )

    return result


@app.post(
    "/reader/case-document",
    response_model=LetterResult | HistoricalAwardResult,
    tags=["reader"],
    summary="Classify and extract a rejection letter or Ombudsman award",
    responses={
        422: {"model": ErrorResult, "description": "Invalid file or unsupported document type"},
        502: {"model": ErrorResult, "description": "LLM service error"},
    },
)
async def reader_case_document(file: UploadFile = File(...)):
    file_bytes = await _read_upload(file)
    filename = file.filename or "upload"

    try:
        result = extract_case_document(file_bytes, filename)
    except UploadValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail={"error": str(exc), "needs_user_action": True},
        )

    if isinstance(result, ErrorResult):
        if result.error.startswith("Unsupported document type."):
            raise HTTPException(status_code=422, detail=result.model_dump())
        if "LLM provider error" in result.error or "Gemini quota reached" in result.error:
            raise HTTPException(status_code=502, detail=result.model_dump())
        raise HTTPException(status_code=500, detail=result.model_dump())
    return result


@app.post(
    "/reader/policy",
    response_model=PolicyResult,
    tags=["reader"],
    summary="Extract data from a health insurance policy (PDF, JPG, PNG)",
    responses={
        422: {"model": ErrorResult, "description": "Invalid file or unsupported document type"},
        502: {"model": ErrorResult, "description": "LLM service error"},
    },
)
async def reader_policy(file: UploadFile = File(...)):
    file_bytes = await _read_upload(file)
    filename = file.filename or "upload"

    try:
        result = extract_policy(file_bytes, filename)
    except UploadValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail={"error": str(exc), "needs_user_action": True},
        )

    if isinstance(result, ErrorResult):
        if result.error.startswith("Unsupported document type."):
            raise HTTPException(status_code=422, detail=result.model_dump())
        if "LLM provider error" in result.error or "Gemini quota reached" in result.error:
            raise HTTPException(
                status_code=502,
                detail=result.model_dump(),
            )
        raise HTTPException(
            status_code=500,
            detail=result.model_dump(),
        )

    return result


# ---------------------------------------------------------------------------
# Module 2: Knowledge Base router
# ---------------------------------------------------------------------------
app.include_router(kb_router)
app.include_router(retriever_router)
app.include_router(analyzer_router)
app.include_router(appeal_router)
app.include_router(orchestrator_router)
