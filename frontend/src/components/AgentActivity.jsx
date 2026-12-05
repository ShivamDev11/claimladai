import { useState } from "react";
import { resumeOrchestratedInvestigation, validateDocumentFile } from "../services/api.js";
import { useInvestigation } from "../context/InvestigationContext.jsx";

const statusLabels = {
  running: "Investigation in progress",
  awaiting_user_input: "Waiting for updated information",
  awaiting_human_review: "Human review required",
  completed: "Investigation ready for review",
  failed: "A module needs attention",
};

const appealStatusLabels = {
  not_requested: "Not requested",
  draft_ready: "Draft ready for human review",
  failed: "Draft generation failed",
};

export default function AgentActivity({ investigation }) {
  const { setInvestigation, setAppeal } = useInvestigation();
  const [letterFile, setLetterFile] = useState(null);
  const [policyFile, setPolicyFile] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  if (!investigation.investigationId) return null;

  const canResume = ["awaiting_user_input", "awaiting_human_review", "failed"]
    .includes(investigation.status);
  const retryOnly = investigation.status === "failed" && !letterFile && !policyFile;
  const documentRetry = retryOnly && investigation.current_agent === "DOCUMENT_AGENT";

  async function resume(event) {
    event.preventDefault();
    setError("");
    if (letterFile) {
      const validation = validateDocumentFile(letterFile, "letter");
      if (validation) return setError(validation);
    }
    if (policyFile) {
      const validation = validateDocumentFile(policyFile, "policy");
      if (validation) return setError(validation);
    }
    if (!letterFile && !policyFile && investigation.status !== "failed") {
      return setError("Upload an updated rejection letter or policy document to resume.");
    }
    setBusy(true);
    try {
      const updated = await resumeOrchestratedInvestigation(
        investigation.investigationId,
        { letterFile, policyFile, retryFailedStep: retryOnly },
      );
      setInvestigation(updated);
      setAppeal(null);
      setLetterFile(null);
      setPolicyFile(null);
    } catch (requestError) {
      setError(requestError.message || "The investigation could not be resumed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="agent-activity content-panel" aria-labelledby="agent-activity-title">
      <div className="agent-activity-heading">
        <div>
          <div className="eyebrow">Explainable orchestration</div>
          <h2 id="agent-activity-title">Agent activity &amp; investigation timeline</h2>
        </div>
        <span className={`agent-status status-${investigation.status}`}>
          {statusLabels[investigation.status] || investigation.status}
        </span>
      </div>
      <p className="agent-current">
        <strong>Current agent:</strong> {investigation.current_agent || "ORCHESTRATOR"}
        {investigation.next_action && <> · <strong>Next:</strong> {investigation.next_action}</>}
      </p>
      <p className="agent-appeal-status">
        <strong>Appeal generation:</strong>{" "}
        {appealStatusLabels[investigation.appealStatus] || "Not requested"}
      </p>

      {investigation.missingInformation?.length > 0 && (
        <div className="agent-review-list">
          <h3>Missing information</h3>
          <ul>{investigation.missingInformation.map((item, index) => <li key={`${item}-${index}`}>{item}</li>)}</ul>
        </div>
      )}
      {investigation.evidenceConflicts?.length > 0 && (
        <div className="agent-review-list agent-conflicts">
          <h3>Evidence conflicts</h3>
          <ul>{investigation.evidenceConflicts.map((item, index) => <li key={`${item}-${index}`}>{item}</li>)}</ul>
        </div>
      )}

      <ol className="agent-timeline">
        {(investigation.events || []).map((event) => (
          <li key={event.event_id} className={`timeline-event event-${event.status?.toLowerCase()}`}>
            <div className="timeline-marker" aria-hidden="true" />
            <div className="timeline-event-body">
              <div className="timeline-event-meta">
                <strong>{event.agent_name}</strong>
                <span>{event.status?.replaceAll("_", " ")}</span>
                <time dateTime={event.timestamp}>{new Date(event.timestamp).toLocaleString()}</time>
              </div>
              <strong>{event.decision}</strong>
              <p>{event.reason}</p>
            </div>
          </li>
        ))}
      </ol>

      {canResume && (
        <form className="agent-resume-form" onSubmit={resume}>
          <h3>Continue with updated documents</h3>
          <p>New uploads are processed by the existing Document Reader. Files are not retained by the orchestrator.</p>
          <div className="row g-3">
            <label className="col-md-6 agent-upload">
              Updated rejection letter
              <input
                className="form-control"
                type="file"
                accept=".pdf,.jpg,.jpeg,.png"
                onChange={(event) => setLetterFile(event.currentTarget.files?.[0] || null)}
              />
            </label>
            <label className="col-md-6 agent-upload">
              Updated policy document
              <input
                className="form-control"
                type="file"
                accept=".pdf"
                onChange={(event) => setPolicyFile(event.currentTarget.files?.[0] || null)}
              />
            </label>
          </div>
          {error && <div className="alert alert-danger mt-3" role="alert">{error}</div>}
          <button type="submit" className="btn btn-outline-primary mt-3" disabled={busy}>
            {busy ? "Resuming…" : documentRetry ? "Re-upload failed document" : retryOnly ? "Retry failed step" : "Resume investigation"}
          </button>
        </form>
      )}
    </section>
  );
}
