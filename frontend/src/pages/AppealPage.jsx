import { useEffect, useState } from "react";
import { Navigate, Link } from "react-router-dom";
import { useInvestigation } from "../context/InvestigationContext.jsx";
import {
  downloadTextFile,
  generateAppeal,
  generateOrchestratedAppeal,
} from "../services/api.js";

export default function AppealPage() {
  const { investigation, appeal, setAppeal, setInvestigation } = useInvestigation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [draftText, setDraftText] = useState(appeal?.plain_text_letter || "");

  useEffect(() => {
    setDraftText(appeal?.plain_text_letter || "");
  }, [appeal]);

  if (!investigation) return <Navigate to="/investigation/new" replace />;
  if (!investigation.analysis) return <Navigate to="/investigation/results" replace />;

  async function createDraft() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      if (investigation.investigationId) {
        const result = await generateOrchestratedAppeal(investigation.investigationId);
        setAppeal(result.appeal);
        setInvestigation(result);
      } else {
        const result = await generateAppeal(investigation);
        setAppeal(result);
      }
    } catch (requestError) {
      setError(requestError.message || "The appeal draft could not be generated.");
    } finally {
      setBusy(false);
    }
  }

  async function copyDraft() {
    setNotice("");
    setError("");
    if (!navigator.clipboard?.writeText) {
      setError("Clipboard access is unavailable in this browser. Select and copy the letter text instead.");
      return;
    }
    try {
      await navigator.clipboard.writeText(draftText);
      setNotice("The draft has been copied to your clipboard.");
    } catch {
      setError("The browser could not copy the draft. Select the letter text and copy it manually.");
    }
  }

  function downloadDraft() {
    downloadTextFile("claimladai-appeal-draft.txt", draftText);
    setNotice("The draft download has started.");
    setError("");
  }

  return (
    <section className="page-section appeal-section">
      <div className="container app-container">
        <Link to="/investigation/results" className="back-link">← Back to investigation results</Link>
        <div className="results-header appeal-header">
          <div className="page-heading">
            <div className="eyebrow">Module 5 · Appeal draft</div>
            <h1>A draft for you to review.</h1>
            <p>Generate only when you are ready. The letter is not sent or submitted automatically.</p>
          </div>
          {!appeal && (
            <button type="button" className="btn btn-primary btn-lg" onClick={createDraft} disabled={busy}>
              {busy ? "Preparing draft…" : "Generate appeal draft"} {!busy && <span aria-hidden="true">✦</span>}
            </button>
          )}
        </div>

        <div className="human-review-banner mb-4">
          <span aria-hidden="true">◎</span>
          <div><strong>Human review required</strong><p>Check all facts, dates, source references, and placeholders. Consider qualified advice before sending.</p></div>
        </div>

        {busy && (
          <div className="processing-box" role="status" aria-live="polite">
            <span className="spinner-border spinner-border-sm" aria-hidden="true" />
            <div><strong>Creating an evidence-linked draft</strong><span>Waiting for the Module 5 appeal generator…</span></div>
          </div>
        )}
        {error && <div className="alert alert-danger" role="alert">{error}</div>}
        {notice && <div className="alert alert-success" role="status">{notice}</div>}

        {appeal ? (
          <div className="appeal-workspace">
            <section className="letter-preview-panel" aria-labelledby="letter-preview-title">
              <div className="letter-toolbar">
                <div><div className="eyebrow">Editable plain-text draft</div><h2 id="letter-preview-title">Appeal letter preview</h2></div>
                <div className="d-flex flex-wrap gap-2">
                  <button type="button" className="btn btn-outline-primary" onClick={copyDraft}>Copy letter</button>
                  <button type="button" className="btn btn-primary" onClick={downloadDraft}>Download .txt</button>
                </div>
              </div>
              <div className="letter-preview">
                <textarea
                  className="letter-preview-input"
                  aria-label="Editable appeal draft"
                  data-testid="letter-preview"
                  value={draftText}
                  onChange={(event) => setDraftText(event.currentTarget.value)}
                  spellCheck="false"
                />
              </div>
              <div className="letter-footer">
                <span>Generated draft · Not submitted</span>
                <button type="button" className="btn btn-link regenerate-button" onClick={createDraft} disabled={busy}>
                  {busy ? "Regenerating…" : "Regenerate draft"}
                </button>
              </div>
            </section>

            <aside className="appeal-sidebar">
              <section className="sidebar-card">
                <div className="eyebrow">Preparation checklist</div>
                <h2>Before sending</h2>
                {appeal.missing_information?.length ? (
                  <ul className="review-list">
                    {appeal.missing_information.map((item, index) => <li key={`${item}-${index}`}>{item}</li>)}
                  </ul>
                ) : <p className="sidebar-note">No additional missing details were returned. Review the letter and fill any placeholders.</p>}
              </section>
              <section className="sidebar-card appeal-reference-card">
                <div className="eyebrow">Draft details</div>
                <h2>{appeal.subject}</h2>
                <p><strong>To:</strong> {appeal.recipient}</p>
                {appeal.reference_details?.length > 0 && (
                  <ul>{appeal.reference_details.map((item, index) => <li key={`${item}-${index}`}>{item}</li>)}</ul>
                )}
                {appeal.supporting_documents?.length > 0 && (
                  <>
                    <div className="subsection-label mt-3">Suggested attachments</div>
                    <ul>{appeal.supporting_documents.map((item, index) => <li key={`${item}-${index}`}>{item}</li>)}</ul>
                  </>
                )}
              </section>
              <div className="notice-box notice-amber"><strong>Draft only</strong><p>{appeal.disclaimer}</p></div>
            </aside>
          </div>
        ) : (
          <div className="appeal-empty-state">
            <div className="empty-illustration" aria-hidden="true">✎</div>
            <h2>Your review comes first.</h2>
            <p>When you choose to generate, Module 5 will use the investigation results to prepare a source-grounded draft. It will remain here for you to review.</p>
            {!busy && <button type="button" className="btn btn-primary" onClick={createDraft}>Generate appeal draft</button>}
          </div>
        )}
      </div>
    </section>
  );
}
