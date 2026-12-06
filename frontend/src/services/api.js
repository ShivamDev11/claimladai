const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || "http://localhost:8000"
).replace(/\/+$/, "");

const configuredMaxFileSize = Number(import.meta.env.VITE_MAX_FILE_SIZE_BYTES);
export const MAX_FILE_SIZE_BYTES = Number.isSafeInteger(configuredMaxFileSize)
  && configuredMaxFileSize > 0
  ? configuredMaxFileSize
  : 10 * 1024 * 1024;
const MAX_FILE_SIZE_MB = MAX_FILE_SIZE_BYTES / (1024 * 1024);
const LETTER_EXTENSIONS = new Set(["pdf", "jpg", "jpeg", "png"]);

export class ApiError extends Error {
  constructor(stage, message, status = null) {
    super(`${stage}: ${message}`);
    this.name = "ApiError";
    this.stage = stage;
    this.status = status;
  }
}

function responseError(payload, status) {
  const detail = payload?.detail;
  if (typeof detail === "string") return detail;
  if (typeof detail?.error === "string") return detail.error;
  if (typeof payload?.error === "string") return payload.error;
  if (typeof payload?.message === "string") return payload.message;
  return `The server returned HTTP ${status}.`;
}

async function request(path, options, stage) {
  let response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, options);
  } catch {
    throw new ApiError(
      stage,
      `Could not connect to the ClaimLadai backend at ${API_BASE_URL}. Check that it is running and try again.`,
    );
  }

  const text = await response.text();
  let payload = null;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      throw new ApiError(stage, "The backend returned an unreadable response.", response.status);
    }
  }
  if (!response.ok) {
    throw new ApiError(stage, responseError(payload, response.status), response.status);
  }
  if (payload === null) {
    throw new ApiError(stage, "The backend returned an empty response.", response.status);
  }
  return payload;
}

export function validateDocumentFile(file, kind) {
  if (!file) {
    return kind === "letter"
      ? "Choose an insurance claim rejection letter to continue."
      : "Choose a file to continue.";
  }
  if (file.size === 0) return "The selected file is empty.";
  if (file.size > MAX_FILE_SIZE_BYTES) {
    return `Files must be ${Number(MAX_FILE_SIZE_MB.toFixed(2))} MB or smaller.`;
  }

  const extension = file.name.split(".").pop()?.toLowerCase() || "";
  if (kind === "policy" && extension !== "pdf") {
    return "Upload the policy document as a PDF.";
  }
  if (kind === "letter" && !LETTER_EXTENSIONS.has(extension)) {
    return "Use a PDF, JPG, JPEG, or PNG insurance claim rejection letter.";
  }
  return "";
}

async function uploadDocument(path, file, stage) {
  const formData = new FormData();
  formData.append("file", file);
  return request(
    path,
    { method: "POST", body: formData },
    stage,
  );
}

async function postJson(path, data, stage) {
  return request(
    path,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    },
    stage,
  );
}

export async function runInvestigation(letterFile, policyFile, onStage = () => {}) {
  onStage("Reading rejection letter");
  const letter = await uploadDocument(
    "/reader/letter",
    letterFile,
    "Rejection letter reading",
  );

  onStage("Reading policy document");
  const policy = await uploadDocument(
    "/reader/policy",
    policyFile,
    "Policy document reading",
  );

  onStage("Finding relevant policy and regulatory evidence");
  const evidencePack = await postJson(
    "/retriever/evidence",
    { letter, policy, keyword_only: false },
    "Evidence retrieval",
  );

  onStage("Preparing preliminary AI assessment");
  const analysis = await postJson(
    "/analyzer/analyze",
    { evidence_pack: evidencePack },
    "AI assessment",
  );

  return { letter, policy, evidencePack, analysis };
}

function normalizeOrchestratorResult(result) {
  return {
    ...result,
    investigationId: result.investigation_id,
    evidencePack: result.evidence_pack,
    evidenceConflicts: result.evidence_conflicts || [],
    missingInformation: result.missing_information || [],
    appealStatus: result.appeal_status,
  };
}

export async function startOrchestratedInvestigation(letterFile, policyFile, onStage = () => {}) {
  onStage("Starting agent-orchestrated investigation");
  const formData = new FormData();
  formData.append("letter_file", letterFile);
  if (policyFile) formData.append("policy_file", policyFile);
  const result = await request(
    "/orchestrator/investigate",
    { method: "POST", body: formData },
    "Agent orchestration",
  );
  return normalizeOrchestratorResult(result);
}

export async function resumeOrchestratedInvestigation(
  investigationId,
  { letterFile = null, policyFile = null, retryFailedStep = false } = {},
) {
  const formData = new FormData();
  if (letterFile) formData.append("letter_file", letterFile);
  if (policyFile) formData.append("policy_file", policyFile);
  if (retryFailedStep) formData.append("retry_failed_step", "true");
  const result = await request(
    `/orchestrator/investigations/${encodeURIComponent(investigationId)}/resume`,
    { method: "POST", body: formData },
    "Investigation resume",
  );
  return normalizeOrchestratorResult(result);
}

export async function generateOrchestratedAppeal(investigationId) {
  const result = await request(
    `/orchestrator/investigations/${encodeURIComponent(investigationId)}/generate-appeal`,
    { method: "POST" },
    "Appeal draft generation",
  );
  return normalizeOrchestratorResult(result);
}

export function generateAppeal(investigation) {
  return postJson(
    "/appeal/generate",
    {
      evidence_pack: investigation.evidencePack,
      analysis: investigation.analysis,
      letter: investigation.letter,
      policy: investigation.policy,
    },
    "Appeal draft generation",
  );
}

export function downloadTextFile(filename, text) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
