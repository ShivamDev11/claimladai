import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  MAX_FILE_SIZE_BYTES,
  startOrchestratedInvestigation,
  validateDocumentFile,
} from "../services/api.js";
import { useInvestigation } from "../context/InvestigationContext.jsx";

function DocumentPicker({ id, title, description, accept, kind, file, onFileChange, error }) {
  const maxFileSizeMb = Number((MAX_FILE_SIZE_BYTES / (1024 * 1024)).toFixed(2));
  return (
    <div className={`upload-card ${error ? "upload-card-error" : ""}`}>
      <label className="upload-title" htmlFor={id}>{title}</label>
      <p className="upload-description">{description}</p>
      <input
        id={id}
        className="form-control upload-input"
        type="file"
        accept={accept}
        onChange={(event) => {
          onFileChange(event.currentTarget.files?.[0] || null);
          event.currentTarget.value = "";
        }}
        aria-describedby={`${id}-hint ${id}-error`}
        aria-invalid={Boolean(error)}
      />
      <div className="upload-hint" id={`${id}-hint`}>
        {kind === "letter" ? "PDF, JPG, JPEG, or PNG" : "PDF only"} · {maxFileSizeMb} MB maximum
      </div>
      {file && (
        <div className="selected-file">
          <span className="selected-file-icon">PDF</span>
          <span className="selected-file-name" title={file.name}>{file.name}</span>
          <span className="selected-file-size">{(file.size / (1024 * 1024)).toFixed(2)} MB</span>
          <button type="button" className="btn btn-link btn-sm remove-file" onClick={() => onFileChange(null)}>
            Remove<span className="visually-hidden"> {title}</span>
          </button>
        </div>
      )}
      <div className="field-error" id={`${id}-error`} role={error ? "alert" : undefined}>{error}</div>
    </div>
  );
}

export default function NewInvestigationPage() {
  const navigate = useNavigate();
  const { setInvestigation, setAppeal } = useInvestigation();
  const [letterFile, setLetterFile] = useState(null);
  const [policyFile, setPolicyFile] = useState(null);
  const [letterError, setLetterError] = useState("");
  const [policyError, setPolicyError] = useState("");
  const [error, setError] = useState("");
  const [stage, setStage] = useState("");
  const [busy, setBusy] = useState(false);

  function chooseFile(kind, file) {
    const validation = file ? validateDocumentFile(file, kind) : "";
    if (kind === "letter") {
      setLetterFile(validation ? null : file);
      setLetterError(validation);
    } else {
      setPolicyFile(validation ? null : file);
      setPolicyError(validation);
    }
    setError("");
  }

  async function submit(event) {
    event.preventDefault();
    const nextLetterError = validateDocumentFile(letterFile, "letter");
    const nextPolicyError = policyFile ? validateDocumentFile(policyFile, "policy") : "";
    setLetterError(nextLetterError);
    setPolicyError(nextPolicyError);
    setError("");
    if (nextLetterError || nextPolicyError) return;

    setBusy(true);
    setStage("Preparing document reading");
    try {
      const result = await startOrchestratedInvestigation(letterFile, policyFile, setStage);
      setInvestigation(result);
      setAppeal(null);
      navigate("/investigation/results");
    } catch (requestError) {
      setError(requestError.message || "The investigation could not be completed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="page-section">
      <div className="container app-container narrow-container">
        <Link to="/" className="back-link">← Back to home</Link>
        <div className="page-heading">
          <div className="eyebrow">New investigation</div>
          <h1>Let&apos;s look at the documents.</h1>
          <p>Upload an insurer-issued claim rejection letter or a historical Insurance Ombudsman award. The system identifies the document type from its content.</p>
        </div>

        <form onSubmit={submit} noValidate>
          <div className="upload-panel">
            <div className="upload-panel-heading">
              <span className="step-pill">01</span>
              <div><h2>Your documents</h2><p>Choose clear, readable files. You can replace or remove them before starting.</p></div>
            </div>
            <DocumentPicker
              id="rejection-letter"
              title="Claim Rejection Letter or Ombudsman Award"
              description="Upload an insurer-issued claim rejection letter or a historical Insurance Ombudsman award. The system identifies the document type from its content."
              accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png"
              kind="letter"
              file={letterFile}
              onFileChange={(file) => chooseFile("letter", file)}
              error={letterError}
            />
            <DocumentPicker
              id="policy-document"
              title="Health Insurance Policy (Optional)"
              description="Upload the applicable policy wording for comparison and clause verification."
              accept=".pdf,application/pdf"
              kind="policy"
              file={policyFile}
              onFileChange={(file) => chooseFile("policy", file)}
              error={policyError}
            />
          </div>

          <div className="notice-box notice-neutral">
            <strong>Before you continue</strong>
            <p>
              Files are sent to the backend and configured Gemini service.
              Larger multipart uploads may be temporarily spooled by the
              backend framework to its system temp directory; upload streams
              are closed after a bounded read. The app does not retain uploaded
              files. Avoid uploading personal documents unless your provider
              and data-handling requirements allow it.
            </p>
          </div>

          {error && <div className="alert alert-danger mt-4" role="alert">{error}</div>}
          {busy && (
            <div className="processing-box" role="status" aria-live="polite">
              <span className="spinner-border spinner-border-sm" aria-hidden="true" />
              <div><strong>Working on your investigation</strong><span>{stage}</span></div>
            </div>
          )}

          <div className="form-actions">
            <Link to="/" className="btn btn-outline-secondary">Cancel</Link>
            <button type="submit" className="btn btn-primary btn-lg" disabled={busy}>
              {busy ? "Processing…" : "Start investigation"} {!busy && <span aria-hidden="true">→</span>}
            </button>
          </div>
        </form>
      </div>
    </section>
  );
}
