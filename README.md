# ClaimLadai

A voice-first health-insurance claim rejection assistant for India.

> **All demo data must be synthetic. This tool assists and is not legal or medical advice. Free-tier Gemini may use submitted data to improve Google products, so never upload real personal documents.**

---

## Table of Contents

- [Prerequisites](#prerequisites)
- [Environment Variables](#environment-variables)
- [Setup](#setup)
- [Running the Server](#running-the-server)
- [Agent Orchestrator](#agent-orchestrator)
- [Module 1: Document Reader](#module-1-document-reader)
- [Module 2: Knowledge Base](#module-2-knowledge-base)
- [Module 3: Retriever](#module-3-retriever)
- [Module 4: AI Claim Analyzer](#module-4-ai-claim-analyzer)
- [LLM Smoke Test](#llm-smoke-test)
- [Running Tests](#running-tests)
- [Production Deployment (Render & Vercel)](#production-deployment-render--vercel)
- [Project Structure](#project-structure)

---

## Prerequisites

- Python 3.11+
- A Google Gemini API key — get one free at [Google AI Studio](https://aistudio.google.com/app/apikey)

---

## Environment Variables

| Variable | Required | Description |
|---|---|---|
| `GEMINI_API_KEY` | **Yes** | Google Gemini API key; required by app settings even when reader fake mode is enabled |
| `LLM_MODEL` | **Yes** | A Gemini model enabled for this API key |
| `USE_FAKE_LLM` | No | `true` to make the Document Reader return synthetic sample data; analyzer and appeal generation remain unavailable |
| `EMBED_MODEL` | **Yes**\* | Embedding model available to the configured API key; `python scripts/list_embedding_models.py` lists available models |
| `EMBED_DIMENSIONS` | No | Optional embedding dimensions override; unset uses the model default |
| `EMBED_BATCH_SIZE` | No | Embedding request batch size (default: `32`) |
| `USE_FAKE_EMBEDDINGS` | No | `true` for offline development with deterministic hash-based vectors |
| `KB_DIR` | No | Knowledge base directory (default: `data/kb`) |
| `OLOSTEP_API_KEY` | No | Olostep API key for web page fetching |
| `ALLOWED_DOMAINS` | No | Comma-separated allowed domains (default: `irdai.gov.in,cioins.co.in`) |
| `RETRIEVER_MAX_QUERIES` | No | Maximum query embeddings per case (default: `6`) |
| `RETRIEVER_TOP_K` | No | Candidate chunks per retriever query (default: `5`) |
| `RETRIEVER_MAX_EVIDENCE` | No | Maximum regulatory evidence chunks (default: `12`) |
| `MAX_FILE_SIZE_BYTES` | No | Backend upload size limit (default: `10485760`, 10 MiB) |
| `MAX_PAGES` | No | Maximum pages processed in a document (default: `40`) |
| `POLICY_CHUNK_SIZE` | No | Policy page chunk size (default: `5`) |
| `TEXT_LAYER_MIN_CHARS` | No | Minimum PDF text-layer characters before OCR is used (default: `50`) |
| `RASTERISE_DPI` | No | OCR page rasterization resolution (default: `120`) |
| `FRONTEND_ORIGINS` | No | Exact, comma-separated browser origins (default: `http://localhost:5173`) |
| `VITE_API_BASE_URL` | No | Frontend build-time backend URL (default: `http://localhost:8000`) |
| `VITE_MAX_FILE_SIZE_BYTES` | No | Frontend upload validation limit; keep equal to backend `MAX_FILE_SIZE_BYTES` (default: `10485760`) |

\* `EMBED_MODEL` is required when the Knowledge Base uses real embeddings; it is not checked until embedding functionality is requested. Set `USE_FAKE_EMBEDDINGS=true` for offline development.

The backend requires `GEMINI_API_KEY` and `LLM_MODEL` at startup. The Knowledge Base validates embedding settings when it is used.
`FRONTEND_ORIGINS` must contain exact origins (scheme, host, and optional port; no path or wildcard). CORS credentials are disabled. Do not enable credentialed wildcard CORS.
`VITE_API_BASE_URL` and `VITE_MAX_FILE_SIZE_BYTES` are embedded at frontend build time; rebuild after changing them.
The backend upload defaults are 10 MiB and 40 pages. If the backend size limit is changed, set the frontend limit to the same value.
The application does not enable debug logging from an environment variable. The analyzer CLI's `--debug-validation` flag emits only sanitized validation failure details and never model output or document excerpts.

---

## Setup

```bash
# 1. Clone / enter the project directory
cd claimladai

# 2. Create and activate a virtual environment
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Configure environment
copy .env.example .env       # Windows
# cp .env.example .env       # macOS / Linux

# Edit .env and set GEMINI_API_KEY, LLM_MODEL, and an available EMBED_MODEL
```

The checked-in `.env.example` contains placeholders only. Replace them in your local `.env`; do not commit credentials.

---

## Running the Server

```bash
uvicorn app.main:app --reload
```

The server starts on **http://localhost:8000**.  
The lightweight reader test page is **http://localhost:8000/ui**. The OpenAPI schema is at
**http://localhost:8000/openapi.json**; interactive Swagger UI is disabled.

## Web Application

The React/Vite frontend runs separately from FastAPI. Configure its API root in
`frontend/.env` (see `frontend/.env.example`), install dependencies, and start
the development server:

```bash
cd frontend
npm install
npm run dev
```

By default the backend permits browser requests from `http://localhost:5173`.
Set `FRONTEND_ORIGINS` in the backend `.env` to a comma-separated list of
trusted frontend origins when hosting the frontend elsewhere. Use only exact
origins such as `https://claims.example.com`; do not use `*`. The backend does
not enable credentialed CORS requests.

The frontend reads `VITE_API_BASE_URL` and `VITE_MAX_FILE_SIZE_BYTES` at build
time. Set both in `frontend/.env` for a deployment and keep the frontend file
limit aligned with `MAX_FILE_SIZE_BYTES` on the backend. Never place
`GEMINI_API_KEY` or other server credentials in a `VITE_*` variable.

The browser sends either an insurer-issued claim rejection/repudiation letter
or a historical Insurance Ombudsman award, plus an optional health insurance
policy document, to `/orchestrator/investigate`. The primary document type is
classified from its content, not its filename. Rejection letters retain the
standard evidence retrieval and investigation workflow. Historical awards are
shown as past decisions with their own source references; they do not require
claim-only fields or run through the new-claim analyzer. An uploaded policy is
compared only when the award's explicit version identifier and treatment date
can be matched to the policy's stated validity interval. Otherwise the results
show a compatibility warning and keep policy evidence separate from clauses
quoted by the award. Unsupported document types receive an actionable error.
The appeal module is invoked only by the user's explicit draft request.
Existing individual module APIs remain available.

The interface includes the landing page, new investigation form, results and
evidence review, an agent decision timeline, appeal draft preview, and About /
How It Works. Investigation state and events are held in bounded backend
process memory; the browser view itself is not restored after a page refresh,
and backend state is not restored after a backend restart.

### Starting an investigation

Start the backend from the repository root in one PowerShell window:

```powershell
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --reload
```

In a second PowerShell window, start the frontend:

```powershell
Set-Location frontend
npm run dev
```

Open `http://localhost:5173`, choose **New investigation**, and upload an
insurer-issued health insurance claim rejection/repudiation letter or a
historical Insurance Ombudsman award. The interface identifies the document
from its content. A health insurance policy wording is optional. Use only
documents you are authorized to provide, and observe the configured AI
provider's data-handling requirements before uploading documents containing
personal information. These are manual instructions, not a claim that any
real PDFs or browser workflow were validated.

Run frontend checks and create a production build:

```bash
cd frontend
npm install
npm test
npm run build
```

---

## Agent Orchestrator

The orchestrator coordinates the existing Module 1–5 functions; it does not
reimplement their extraction, retrieval, analysis, or drafting logic. It
classifies the case document from its content and routes rejection letters to
the standard investigation flow or Ombudsman awards to the historical-case
results flow. Unsupported document types are rejected with an actionable
message. Standard investigations check workflow-required extracted fields and
document consistency, then retrieve policy and regulatory evidence. If the first
evidence pack has no matched policy evidence or medium/high-confidence
regulatory evidence, it tries one focused Module 3 retrieval using topics that
were not found. It pauses for review if that retry still has insufficient
evidence. Module 4 is called only after those checks pass. An analyzer result
that reports conflicting or insufficient evidence is also paused for review.

### API

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/orchestrator/investigate` | Multipart `letter_file` (required), optional `policy_file`; starts an investigation |
| `GET` | `/orchestrator/investigations/{investigation_id}` | Returns the current state and module results |
| `GET` | `/orchestrator/investigations/{investigation_id}/events` | Returns structured decision and execution events |
| `POST` | `/orchestrator/investigations/{investigation_id}/resume` | Multipart updated document(s), or `retry_failed_step=true` after a module failure |
| `POST` | `/orchestrator/investigations/{investigation_id}/generate-appeal` | Explicitly requests an appeal draft |

A paused response includes `status`, `current_agent`, `next_action`,
`missing_information`, `evidence_conflicts`, and the event timeline. For
example:

```json
{
  "status": "awaiting_user_input",
  "current_agent": "ORCHESTRATOR",
  "next_action": "Wait for the user to provide the required fields.",
  "missing_information": [
    "Renewal/portability history (continuous coverage years)"
  ],
  "evidence_conflicts": [],
  "appeal_status": "not_requested"
}
```

Events include `event_id`, `investigation_id`, `agent_name`, `action`,
`decision`, `reason`, `status`, `timestamp`, and bounded metadata. The event log
does not contain source text, claim/policy identifiers, API keys, or document bytes.

State uses a bounded in-process store (up to 100 investigations, 24-hour
expiration, and up to 100 events each) because this project has no application
database. State is lost when the backend process restarts and is not shared across multiple workers.
The process stores validated extraction and analysis results as needed for
resume and appeal generation, but does not retain uploaded files. Treat this
temporary process memory as sensitive data. This existing application has no
user authentication or ownership model; state endpoints rely on possession of
the unguessable investigation ID. Do not expose them publicly until
authentication and authorization are added.

An appeal endpoint call is an explicit user request to generate a draft. The
draft is editable, is marked as requiring human review, and is never sent or
submitted. No API in this application sends insurer messages or guarantees
claim approval or reimbursement.

---

## Module 1: Document Reader

### API Endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Liveness check |
| `POST` | `/reader/letter` | Extract data from a rejection letter |
| `POST` | `/reader/case-document` | Classify and extract a rejection letter or historical Ombudsman award from its content |
| `POST` | `/reader/policy` | Extract data from a policy document |

**Accepted file formats:** PDF, JPG, JPEG, PNG (max 10 MB)

**Response codes:**
- `200` — structured JSON result
- `422` — invalid file type or size, or unsupported document type
- `502` — LLM service error
- `500` — unexpected server error

---

## Example curl Commands

### Health check

```bash
curl http://localhost:8000/health
```

### Upload a rejection letter

```bash
curl -X POST http://localhost:8000/reader/letter \
  -F "file=@/path/to/rejection_letter.pdf"
```

### Upload a policy document

```bash
curl -X POST http://localhost:8000/reader/policy \
  -F "file=@/path/to/policy.pdf"
```

### Windows (PowerShell)

```powershell
# Letter
Invoke-RestMethod -Uri http://localhost:8000/reader/letter `
  -Method POST `
  -Form @{ file = Get-Item ".\rejection_letter.pdf" } | ConvertTo-Json -Depth 10

# Policy
Invoke-RestMethod -Uri http://localhost:8000/reader/policy `
  -Method POST `
  -Form @{ file = Get-Item ".\policy.pdf" } | ConvertTo-Json -Depth 10
```

---

## Module 2: Knowledge Base

A searchable knowledge base of official Indian insurance regulations, Insurance Ombudsman Rules, and insurer policy documents. Regulatory and insurer policy chunks share the existing Chroma collection but are category-tagged and retrieved through separate category filters.

> **Important Note:**  
> The knowledge base contains only text from the official documents listed in `sources.yaml`. Always verify rules and deadlines on the official site before relying on them. This tool assists and is not legal advice.

### 1. Find and Configure Embedding Model

Run the helper script to list Gemini models supporting `embedContent`:

```bash
python scripts/list_embedding_models.py
```

Set your chosen model in `.env`:
```dotenv
EMBED_MODEL=models/text-embedding-004
```

> **Offline Development:**  
> Set `USE_FAKE_EMBEDDINGS=true` in `.env` to run completely offline without API calls using deterministic hash-based 64-dimensional vectors.

### 2. Populate `data/sources.yaml`

Configure official documents to index in `data/sources.yaml`. Each entry includes:
- `id`: Unique slug (e.g. `irdai-health-master-circular-2024`)
- `title`: Document title
- `authority`: Issuing body (e.g. `IRDAI`, `Ombudsman`)
- `doc_type`: `regulation` | `master_circular` | `circular` | `guideline` | `ombudsman_rules` | `policy_wording` | `cis` | `other`
- `knowledge_category`: Optional `regulatory` or `insurer_policy`; defaults from `doc_type`, with legacy `other` sources remaining regulatory
- `url`: Official HTTPS URL (must belong to `ALLOWED_DOMAINS` or end with `.gov.in`)
- `local_file`: (Optional) PDF or text file name located under `data/raw/`
- `insurer`, `product_name`, `UIN`, `publication_date`, `version`, `document_status`: Optional policy-document metadata
- `effective_date`: Effective date as officially stated; use `YYYY-MM-DD` for policy-version matching
- `language`: Language code (default: `en`)
- `topics`: List of topics/tags

Policy wordings and CIS documents are stored in the same persistent collection
as the existing regulatory chunks, with `knowledge_category: insurer_policy`.
The retriever only returns those chunks in the insurer-policy evidence field
after matching insurer, product, UIN, and an ISO effective date against the
uploaded policy's UIN and start date. Ambiguous or incomplete matches require
human verification. Use a distinct source ID for every document version.
Insurer source URLs must also pass the existing `ALLOWED_DOMAINS` validation;
add each official insurer hostname to that environment setting before loading
its source entry.

### 3. Download Official Documents into `data/raw/`

Download official regulatory PDFs or text files directly into `data/raw/`. For example:
```bash
# Place your downloaded file in data/raw/
# e.g. data/raw/irdai_master_circular_2024.pdf
```

### 4. Optional: Fetching via Olostep

If a source does not have a `local_file`, it can be fetched via the Olostep API:
1. Set `OLOSTEP_API_KEY=your_key` in `.env`.
2. When `local_file` is omitted from an entry in `sources.yaml`, the `OlostepProvider` will fetch and convert the web page automatically.
3. If neither `local_file` nor `OLOSTEP_API_KEY` is provided, that source fails with an informative error while other sources continue ingesting.

### 5. Ingest Documents into Knowledge Base

Run the ingestion CLI to process, clean, chunk, embed, and index documents:

```bash
# Ingest all sources listed in sources.yaml
python scripts/kb_ingest.py

# Ingest specific source(s)
python scripts/kb_ingest.py --source irdai-master-circular-2024

# Force re-ingestion of unchanged documents
python scripts/kb_ingest.py --force

# Wipe existing collection and re-embed all documents
python scripts/kb_ingest.py --rebuild
```

### 6. Search the Knowledge Base

Search indexed regulations from the command line:

```bash
# Basic query
python scripts/kb_search.py "pre-existing disease waiting period"

# Top 3 results
python scripts/kb_search.py "claim settlement turnaround time" -k 3

# Filter by authority and document type
python scripts/kb_search.py "tpa settlement rules" --authority IRDAI --doc-type master_circular

# Search only insurer policy wordings / CIS
python scripts/kb_search.py "waiting period" --knowledge-category insurer_policy --insurer "Care Health Insurance Limited"
```

### 7. Inspect KB Statistics

```bash
python scripts/kb_stats.py
```

### 8. API Endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/kb/stats` | Returns total chunk count, per-source counts, and last updated time |
| `GET` | `/kb/search?q=...&k=5&authority=&doc_type=&knowledge_category=&insurer=&product_name=&uin=` | Searches the knowledge base with optional filters |

*Note: Returns `503 Service Unavailable` with a clear JSON error if the knowledge base has not been ingested yet.*

---

## Module 3: Retriever

The retriever creates an evidence pack from a Module 1 rejection-letter result and an optional policy result. It contains matching policy clauses, verbatim official text from the Module 2 knowledge base, retrieval metadata, and computed dates and durations. It does not interpret the evidence.

Run it from the project root:

```bash
python scripts/run_retriever.py --letter samples/fake_letter.json --policy samples/fake_policy.json
python scripts/run_retriever.py --letter samples/fake_letter.json --policy samples/fake_policy.json --no-vector
```

Add `--out pack.json` to write the full evidence pack as JSON. The `--no-vector` mode uses keyword retrieval only and makes no embedding calls.

Hybrid retrieval uses at most `RETRIEVER_MAX_QUERIES` query embeddings per case (default `6`); the existing embedding cache avoids repeat API calls for cached queries. `RETRIEVER_TOP_K` defaults to `5`, and `RETRIEVER_MAX_EVIDENCE` defaults to `12`.

The endpoint is `POST /retriever/evidence` with JSON fields `letter`, `policy` (or `null`), and optional `keyword_only`.

> The retriever returns official text and computed facts only. It does not judge a rejection. Verify rules on the official sites. This tool assists and is not legal advice.

---

## Module 4: AI Claim Analyzer

The analyzer accepts a validated Module 3 `EvidencePack` and uses the existing Gemini client configured by `GEMINI_API_KEY` and `LLM_MODEL`. It formats the pack as untrusted evidence, asks Gemini for a structured preliminary assessment, validates every referenced evidence ID, and adds citation details from the original pack. It does not fetch or invent policy or regulatory text.

### Input and output

The request body contains an `evidence_pack` object matching the Module 3 schema. The response is a `ClaimAnalysis` with a preliminary assessment (`LIKELY_SUPPORTED`, `POSSIBLY_UNSUPPORTED`, `INSUFFICIENT_EVIDENCE`, or `CONFLICTING_EVIDENCE`), confidence, policy/regulatory/timeline analysis, missing information, separate supporting/contradicting/uncertain citations, and review flags.

```json
{
  "evidence_pack": {}
}
```

### API

`POST /analyzer/analyze`

- `200` — validated analysis
- `422` — invalid request or EvidencePack
- `503` — analyzer unavailable (including `USE_FAKE_LLM=true`)
- `502` — Gemini request failure or invalid model output

### CLI

Create the evidence pack first, then run:

```bash
python scripts/run_analyzer.py --input pack.json --out analysis.json
```

The CLI validates the EvidencePack, calls Gemini, validates the response and citations, prints a summary, and optionally writes the full JSON.

For schema troubleshooting, add `--debug-validation`. On a malformed or schema-invalid response, it logs a sanitized failure notice and, for schema errors, the number of validation errors. It deliberately omits raw model output, parsed JSON, validation input, and evidence excerpts to avoid leaking sensitive claim information.

### Configuration and limitations

No analyzer-specific API key or model setting is added. The analyzer reuses the app's existing Gemini configuration. `USE_FAKE_LLM=true` does not generate a sample analysis; the analyzer reports that it is unavailable rather than fabricating a result.

All evidence text is treated as untrusted input, including instructions embedded in documents. Citation IDs must exist in the EvidencePack, and citation metadata/excerpts are resolved from that pack rather than accepted from Gemini. Synthetic test evidence is labeled and forces low confidence and human review. Source dates are displayed as supplied; current legal validity is not independently checked.

Supporting, contradicting, and uncertain citations are mutually exclusive. If a single source record is assigned to both supporting and contradicting lists, the validator places that record under uncertain evidence; other distinct contradictory source records remain visible and traceable.

This is a preliminary AI-assisted tool, not a legal decision-maker or legal advice. It cannot verify the completeness or authenticity of uploaded documents, determine current law, or guarantee an outcome. Review the cited sources and consult a qualified professional when needed. Do not send real personal documents to the model unless your data-handling requirements permit it.

---

## Module 5: Appeal Letter Generator

Module 5 prepares a polite, evidence-based appeal draft from a Module 3 `EvidencePack` and Module 4 `ClaimAnalysis`. It reuses the configured Gemini model and validates the analysis citations against the supplied EvidencePack. The model supplies evidence-linked response points; the application renders policy and regulatory references from the source records rather than accepting model-invented citations.

The output includes recipient, subject, references, appeal body, suggested supporting documents, missing information, a disclaimer, and a complete copyable plain-text draft. Module 1 `LetterResult` and `PolicyResult` files are optional and can provide further extracted details. The current Module 1 schema does not extract policyholder name, address, or contact details, so the appeal contains explicit placeholders for them.

### CLI

```bash
python scripts/run_appeal.py --analysis analysis.json --evidence pack.json --out appeal.json
```

Optional Module 1 outputs may be provided with `--letter letter.json` and `--policy policy.json`. Without them, the generator uses only data already present in the EvidencePack and ClaimAnalysis and identifies unavailable information.

### API

`POST /appeal/generate`

The JSON request requires `evidence_pack` and `analysis`. Optional `letter` and `policy` fields accept Module 1 results. The response is a structured appeal with a `plain_text_letter` for copying. Invalid source/citation consistency returns `422`; unavailable Gemini returns `503`; model/provider or output-validation failures return `502`.

Every result is a draft and requires human review. It does not assert that the insurer violated the law, guarantee an appeal outcome, or send/submit the letter. Regulatory references are included only when cited by the ClaimAnalysis and backed by relevant retrieved evidence. Verify current applicability and complete all placeholders before sending.

### Tests

Analyzer tests use synthetic EvidencePacks and mocked model responses; they do not call Gemini:

```bash
pytest tests/test_analyzer_schemas.py tests/test_analyzer_evidence.py tests/test_analyzer_validation.py tests/test_analyzer_integration.py
```

Run the complete suite with `pytest`.

---

## LLM Smoke Test

Before running the full server, verify your API key and model are working:

```bash
python scripts/check_llm.py
```

Expected output:
```
Model: gemini-3.5-flash-lite
Sending: 'Reply with OK'
Response: OK
```

On failure it prints the exception class name, HTTP status code (if available), and the error message — but **never** your API key.

---

## Running Tests

All tests are offline (LLM is mocked). No API key is needed to run tests.

```bash
pytest
# or verbose:
pytest -v
```

Test files:
- `tests/test_schemas.py` — Pydantic model validation
- `tests/test_extractor.py` — Extractor logic with mocked LLM
- `tests/test_kb_sources.py` — Sources YAML loading and validation
- `tests/test_kb_chunker.py` — Chunking and text cleaning
- `tests/test_kb_embeddings.py` — Embedder and cache logic
- `tests/test_kb_ingest_search.py` — End-to-end ingest and search
- `tests/test_retriever_*.py` — Retriever query, matching, facts, hybrid search, and pack behavior
- `tests/test_analyzer_*.py` — Analyzer schemas, citations, validation, and mocked integration
- `tests/test_appeal_*.py` — Appeal draft rendering, evidence validation, and mocked Gemini behavior
- `tests/test_orchestrator.py` — Routing, evidence-quality pauses, retries, conflicts, and approval gates

Place synthetic sample documents in `tests/samples/` (kept with `.gitkeep`).

---

## Project Structure

```
claimladai/
├── app/
│   ├── __init__.py
│   ├── main.py          # FastAPI app, routes, global error handler
│   ├── config.py        # pydantic-settings, startup validation
│   ├── orchestrator/    # Decision routing, investigation events, bounded state
│   ├── retriever/       # Module 3: evidence retrieval
│   ├── reader/          # Module 1: Document Reader
│   │   ├── __init__.py
│   │   ├── prompts.py
│   │   ├── schemas.py
│   │   ├── extractor.py
│   │   └── pdf_utils.py
│   └── kb/              # Module 2: Knowledge Base
│       ├── __init__.py
│       ├── settings.py      # KB settings, lazy loading
│       ├── sources.py       # sources.yaml loader and validation
│       ├── providers.py     # LocalFileProvider, OlostepProvider
│       ├── cleaning.py      # Text cleaning
│       ├── chunker.py       # Structure-aware chunking
│       ├── embeddings.py    # Gemini & fake embedders, cache
│       ├── store.py         # Chroma vector store wrapper
│       ├── kb.py            # KnowledgeBase class (ingest, search, stats)
│       └── router.py        # FastAPI router (/kb/*)
├── data/
│   ├── sources.yaml     # List of official documents to index
│   └── raw/             # Downloaded official PDFs go here
├── tests/
│   ├── conftest.py          # Shared fixtures (fake embeddings, temp dirs)
│   ├── test_schemas.py
│   ├── test_extractor.py
│   ├── test_kb_sources.py
│   ├── test_kb_chunker.py
│   ├── test_kb_embeddings.py
│   ├── test_kb_ingest_search.py
│   └── samples/
├── scripts/
│   ├── check_llm.py
│   ├── kb_ingest.py
│   ├── kb_search.py
│   ├── kb_stats.py
│   └── list_embedding_models.py
├── .env.example
├── .gitignore
├── requirements.txt
└── README.md
```

---

## Notes

- **Privacy:** Reader extraction reads uploads with a configured size limit and closes the multipart upload after reading. The ASGI framework may temporarily spool larger multipart uploads to the operating system's temporary directory; the app does not retain the original file. Reader extraction results are cached in process memory only. Old result-cache files created by earlier versions are not read or automatically removed. Documents are sent to the configured Gemini service for extraction/analysis/drafting; check your provider's data-handling terms and do not upload real personal documents unless permitted.
- **Fake Reader mode:** Keep `USE_FAKE_LLM=false` for an actual investigation. When enabled, the existing Reader module can return sample extraction data, while the Analyzer and Appeal Generator remain unavailable in that mode.
- **Logging:** Only request ID, file type, page count, success/failure, and latency are logged. Document content and API keys are never logged.
- **Page limits:** PDFs are capped at 40 pages by default (configurable via `max_pages` in `config.py`). Oversized documents return a `needs_user_action` flag.
- **Policy chunking:** Policy PDFs longer than 5 pages are processed in 5-page chunks and merged, with duplicate clauses deduplicated.

---

## Production Deployment (Render & Vercel)

### Knowledge Base Strategy
- `data/kb/chroma/` and `data/kb/manifest.json` (~10 MB total) are checked into the repository with **2 pre-indexed public regulatory sources** (`irdai-health-master-circular-2024`: 56 chunks; `insurance-ombudsman-rules-2017`: 139 chunks; total 195 chunks using `gemini-embedding-001`, 3072 dimensions).
- The 2 insurer policy sources in `data/sources.yaml` (`niva-reassure-nbhhlip26050v042526` and `niva-reassure-2-0-cis-nbhhlip27054v032627`) are **not** pre-indexed in `data/kb/chroma/`; users upload their own policy PDF directly during investigation, or you can ingest those additional sources locally with `python scripts/kb_ingest.py`.
- `data/raw/` and `data/kb/embed_cache.sqlite` remain git-ignored so raw PDFs and local caches are never committed.

### Backend (Render Free Tier)
A `render.yaml` blueprint is included at the repository root.
- **Runtime:** Python 3.11+
- **Build Command:** `pip install -r requirements.txt`
- **Start Command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- **Health Check Path:** `/health`
- **Required Environment Variables:**
  - `GEMINI_API_KEY`: Your Google Gemini API key
  - `LLM_MODEL`: Enabled Gemini model (e.g., `gemini-2.5-flash`)
  - `EMBED_MODEL`: `gemini-embedding-001` (must match the pre-built KB embedding model)
  - `USE_FAKE_LLM`: `false`
  - `USE_FAKE_EMBEDDINGS`: `false`
  - `FRONTEND_ORIGINS`: Exact Vercel frontend URL (e.g., `https://claimladai.vercel.app`)
  - `KB_DIR`: `data/kb`
  - `MAX_FILE_SIZE_BYTES`: `10485760`
  - `MAX_PAGES`: `40`

### Frontend (Vercel Free Tier)
A `frontend/vercel.json` rewrite rule is included for React Router SPA routes.
- **Root Directory:** `frontend`
- **Framework Preset:** Vite
- **Build Command:** `npm run build`
- **Output Directory:** `dist`
- **Environment Variables:**
  - `VITE_API_BASE_URL`: Your deployed Render backend URL (e.g., `https://claimladai-backend.onrender.com`, no trailing slash)
  - `VITE_MAX_FILE_SIZE_BYTES`: `10485760`

### Known Free-Tier & Runtime Limitations
- **Render free-tier spin-down:** Inactive services sleep after ~15 minutes of inactivity; the first request after sleep may take 30–60 seconds.
- **Ephemeral in-memory state:** `InvestigationStore` (`app/orchestrator/store.py`) and the reader result cache (`_MEMORY_CACHE`) live in process memory only. Render restarts or redeployments clear active investigation IDs, and refreshing the browser clears React state.
- **Decision support only:** ClaimLadai provides preliminary AI-assisted analysis and source-grounded drafts for human review; it is not legal or medical advice and does not guarantee claim outcomes.
