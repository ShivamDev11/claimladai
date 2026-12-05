import { Navigate, Link } from "react-router-dom";
import SectionHeading from "../components/SectionHeading.jsx";
import AgentActivity from "../components/AgentActivity.jsx";
import { useInvestigation } from "../context/InvestigationContext.jsx";

const outcomeLabels = {
  LIKELY_SUPPORTED: "Evidence may support a review",
  POSSIBLY_UNSUPPORTED: "Rejection may be unsupported",
  INSUFFICIENT_EVIDENCE: "More information may be needed",
  CONFLICTING_EVIDENCE: "The available evidence is mixed",
};

function display(value, fallback = "Not extracted") {
  return value === null || value === undefined || value === "" ? fallback : value;
}

function extractionStatus(value, field, result, confidence = null) {
  if (!result) {
    return { label: "Awaiting user confirmation", className: "status-awaiting" };
  }
  if (typeof value === "string" && /^\s*(?:not applicable|n\/a)\s*$/i.test(value)) {
    return {
      label: "Not applicable (reader-extracted; verify source)",
      className: "status-not-applicable",
    };
  }
  const needsConfirmation = value === null || value === undefined || value === ""
    ? result?.needs_user_action || result?.unreadable_or_missing?.includes(field)
    : confidence === "low" || result?.unreadable_or_missing?.includes(field);
  if (needsConfirmation) {
    return { label: "Awaiting user confirmation", className: "status-awaiting" };
  }
  if (value === null || value === undefined || value === "") {
    return { label: "Not found in supplied documents", className: "status-not-found" };
  }
  return { label: "Found in supplied documents", className: "status-found" };
}

function InformationItem({ label, value, status, detail }) {
  return (
    <li className="information-item">
      <div className="information-item-heading">
        <strong>{label}</strong>
        <span className={status.className}>{status.label}</span>
      </div>
      {value && <span>{value}</span>}
      {detail && <span>{detail}</span>}
    </li>
  );
}

function MissingInformationPanel({ letter, policy, analysis, investigation }) {
  const rejectedAmountStatus = extractionStatus(
    letter?.rejected_amount,
    "rejected_amount",
    letter,
    letter?.field_confidence?.rejected_amount,
  );
  const deadlineStatus = extractionStatus(
    letter?.deadline_mentioned_in_letter,
    "deadline_mentioned_in_letter",
    letter,
    letter?.field_confidence?.deadline_mentioned_in_letter,
  );
  const coverageYearsStatus = extractionStatus(
    policy?.continuous_coverage_years,
    "continuous_coverage_years",
    policy,
  );
  const policyholderStatus = {
    label: "Awaiting user confirmation",
    className: "status-awaiting",
  };
  const knownFields = new Set([
    "rejected_amount",
    "deadline_mentioned_in_letter",
    "continuous_coverage_years",
  ]);
  const otherReaderFields = [
    ...(letter?.unreadable_or_missing || []).map((field) => ({ document: "Letter", field })),
    ...(policy?.unreadable_or_missing || []).map((field) => ({ document: "Policy", field })),
  ].filter(({ field }) => !knownFields.has(field));
  const otherMissing = [
    ...(analysis?.missing_information || []).map((item) => ({
      information: item.information,
      detail: item.why_it_could_change_assessment,
    })),
    ...(investigation.missingInformation || [])
      .filter((item) => !item.toLowerCase().includes("renewal/portability history"))
      .map((item) => ({ information: item })),
  ];

  return (
    <section className="content-panel h-100" aria-labelledby="missing-title">
      <SectionHeading id="missing-title" eyebrow="What may still be needed" title="Missing information" />
      <p className="information-status-note">
        A value is marked “Not applicable” only when the supplied source explicitly says so.
        Missing values are not assumed to be inapplicable.
      </p>
      <ul className="review-list information-list">
        <InformationItem
          label="Rejected amount"
          value={letter?.rejected_amount === null || letter?.rejected_amount === undefined
            ? null
            : formatAmount(letter.rejected_amount)}
          status={rejectedAmountStatus}
          detail={letter?.rejected_amount_verbatim || null}
        />
        <InformationItem
          label="Appeal deadline"
          value={letter?.deadline_mentioned_in_letter || null}
          status={deadlineStatus}
          detail={letter?.appeal_or_grievance_info_mentioned || null}
        />
        <InformationItem
          label="Policyholder details"
          value="Name, address, and contact details are not extracted by the Document Reader."
          status={policyholderStatus}
          detail="Verify and add these details yourself before using an appeal draft."
        />
        <InformationItem
          label="Renewal/portability history"
          value={policy?.continuous_coverage_years === null
            || policy?.continuous_coverage_years === undefined
            ? null
            : `${policy.continuous_coverage_years} years of continuous coverage extracted`}
          status={coverageYearsStatus}
          detail="Verify against renewal and portability records, including any gaps."
        />
        {otherReaderFields.map(({ document, field }) => (
          <InformationItem
            key={`${document}-${field}`}
            label={`${document} field: ${field.replaceAll("_", " ")}`}
            status={{
              label: "Awaiting user confirmation",
              className: "status-awaiting",
            }}
            detail="The reader marked this field as unreadable or missing."
          />
        ))}
        {otherMissing.map((item, index) => (
          <InformationItem
            key={`${item.information}-${index}`}
            label={item.information}
            status={{
              label: "Missing or unverified",
              className: "status-awaiting",
            }}
            detail={item.detail}
          />
        ))}
      </ul>
      {!otherMissing.length && !otherReaderFields.length && (
        <EmptyEvidence>
          No other investigation-specific missing items were returned. Confirm the original documents before relying on this assessment.
        </EmptyEvidence>
      )}
    </section>
  );
}

function formatAmount(amount) {
  if (amount === null || amount === undefined) return "Not extracted";
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2,
  }).format(amount);
}

function EvidenceCard({ item, kind }) {
  const title = item.source_title || item.section_label || item.evidence_type || "Evidence";
  const evidenceLabels = {
    policy: "User-uploaded policy",
    insurer_policy_kb: "Insurer policy knowledge base",
    irdai: "Regulatory source",
    regulatory: "Regulatory source",
    ombudsman: "Ombudsman decision",
  };
  const kindLabel = {
    supporting: "Supporting",
    contradicting: "Contradicting",
    uncertain: "Uncertain",
  }[kind];
  return (
    <article className={`evidence-card evidence-${kind}`}>
      <div className="evidence-card-top">
        <span className={`evidence-tag tag-${kind}`}>{kindLabel}</span>
        <span className="source-page">{evidenceLabels[item.evidence_type] || "Evidence"}</span>
        <span className="source-page">{item.page ? `Page ${item.page}` : "Page not identified"}</span>
      </div>
      <h3>{title}</h3>
      {item.excerpt && <blockquote>{item.excerpt}</blockquote>}
      <div className="evidence-source">
        {item.source_id && <span>Source: {item.source_id}</span>}
        {item.url && <a href={item.url} target="_blank" rel="noreferrer">Open source ↗</a>}
      </div>
    </article>
  );
}

function KnowledgeEvidenceCards({ items, label }) {
  if (!items.length) return <EmptyEvidence>No {label.toLowerCase()} were retrieved for this case.</EmptyEvidence>;
  return (
    <div className="row g-3">
      {items.map((item, index) => (
        <div className="col-md-6" key={`${item.source_id}-${item.pages}-${index}`}>
          <article className="detail-card regulatory-card">
            <div className="regulatory-meta">
              {label} · {item.authority} · {item.confidence} confidence · {item.pages || "Page not identified"}
            </div>
            <h3>{item.title}</h3>
            <p>Source ID: {item.source_id}</p>
            {item.insurer && <p>Insurer: {item.insurer}</p>}
            {item.product_name && <p>Product: {item.product_name}</p>}
            {item.uin && <p>UIN: {item.uin}</p>}
            {item.version && <p>Version: {item.version}</p>}
            {item.document_status && <p>Document status: {item.document_status}</p>}
            {item.publication_date && <p>Publication date: {item.publication_date}</p>}
            {item.effective_date && <p>Effective date: {item.effective_date}</p>}
            {item.section_label && <div className="source-page">{item.section_label}</div>}
            <blockquote>{item.text}</blockquote>
            <a href={item.url} target="_blank" rel="noreferrer">Verify at source ↗</a>
          </article>
        </div>
      ))}
    </div>
  );
}

function EmptyEvidence({ children }) {
  return <div className="empty-note">{children}</div>;
}

export default function ResultsPage() {
  const { investigation } = useInvestigation();
  if (!investigation) return <Navigate to="/investigation/new" replace />;

  const { letter, policy, evidencePack, analysis } = investigation;
  if (!letter || !evidencePack || !analysis) {
    return (
      <section className="page-section results-section">
        <div className="container app-container">
          <div className="results-header">
            <div>
              <div className="eyebrow">Investigation results</div>
              <h1>Your investigation needs another step.</h1>
              <p>The orchestrator has paused rather than infer missing details or report an incomplete analysis as complete.</p>
            </div>
          </div>
          <AgentActivity investigation={investigation} />
          <MissingInformationPanel
            letter={investigation.letter}
            policy={investigation.policy}
            analysis={investigation.analysis}
            investigation={investigation}
          />
          <Link className="btn btn-outline-secondary mt-4" to="/investigation/new">Start another investigation</Link>
        </div>
      </section>
    );
  }
  const confidence = (analysis.confidence || "").toLowerCase();
  const supporting = analysis.supporting_evidence || [];
  const contradicting = analysis.contradicting_evidence || [];
  const regulatory = evidencePack.regulatory_evidence || [];
  const insurerPolicyKb = evidencePack.insurer_policy_evidence || [];
  const ombudsmanDecisions = evidencePack.ombudsman_decision_evidence || [];
  const uploadedPolicyEvidence = evidencePack.policy_evidence || [];
  const policyClauses = analysis.policy_analysis?.cited_clauses || [];
  const warningItems = [...(analysis.warnings || []), ...(evidencePack.warnings || [])];

  return (
    <section className="page-section results-section">
      <div className="container app-container">
        <div className="results-header">
          <div>
            <div className="eyebrow">Investigation results</div>
            <h1>Your documents, brought together.</h1>
            <p>Review the extracted details and sources carefully. This is a preliminary AI-assisted assessment.</p>
          </div>
          {!investigation.evidenceConflicts?.length && (
            <Link className="btn btn-primary" to="/investigation/appeal">Prepare appeal draft <span aria-hidden="true">→</span></Link>
          )}
        </div>

        <AgentActivity investigation={investigation} />

        <section className="overview-panel" aria-labelledby="claim-overview-title">
          <div className="panel-title-row"><span className="panel-icon icon-blue">⌕</span><div><div className="eyebrow">Claim overview</div><h2 id="claim-overview-title">Extracted from your documents</h2></div></div>
          <div className="overview-grid">
            <div><span>Claim number</span><strong>{display(letter.claim_number)}</strong></div>
            <div><span>Policy number</span><strong>{display(letter.policy_number || policy?.policy_number)}</strong></div>
            <div><span>Insurer</span><strong>{display(letter.insurer_name || policy?.insurer_name)}</strong></div>
            <div><span>Claimed amount</span><strong>{formatAmount(letter.claimed_amount)}</strong></div>
            <div className="overview-wide"><span>Rejection reason</span><strong>{display(letter.rejection_reason_verbatim)}</strong></div>
          </div>
          {letter.needs_user_action && <div className="inline-warning"><strong>Check the letter extraction:</strong> {letter.user_action_reason}</div>}
          {policy?.needs_user_action && <div className="inline-warning"><strong>Check the policy extraction:</strong> {policy.user_action_reason}</div>}
        </section>

        <section className="assessment-panel" aria-labelledby="assessment-title">
          <div className="panel-title-row"><span className="panel-icon icon-amber">✳</span><div><div className="eyebrow">AI-assisted assessment</div><h2 id="assessment-title">Preliminary review</h2></div></div>
          <div className="assessment-content">
            <div className={`assessment-outcome outcome-${analysis.assessment.outcome.toLowerCase()}`}>
              <span className="outcome-caption">Preliminary outcome</span>
              <strong>{outcomeLabels[analysis.assessment.outcome] || analysis.assessment.outcome}</strong>
              <span className="confidence-chip">Confidence: {display(confidence, "unknown")}</span>
            </div>
            <div className="assessment-explanation">
              <div className="subsection-label">AI-generated summary</div>
              <p>{analysis.executive_summary.text}</p>
              <div className="subsection-label mt-4">Assessment explanation</div>
              <p>{analysis.assessment.explanation}</p>
            </div>
          </div>
          <div className="human-review-banner">
            <span aria-hidden="true">◎</span>
            <div><strong>{analysis.needs_human_review ? "Human review required" : "Please review before acting"}</strong><p>This assessment is not a legal decision or advice. Verify the sources and consider qualified help.</p></div>
          </div>
        </section>

        <div className="row g-4 evidence-columns">
          <div className="col-lg-6">
            <section className="content-panel h-100" aria-labelledby="supporting-title">
              <SectionHeading id="supporting-title" eyebrow="ClaimAnalysis citations" title="Supporting evidence" className="panel-heading" />
              {supporting.length ? supporting.map((item) => <EvidenceCard key={item.evidence_id} item={item} kind="supporting" />) : <EmptyEvidence>No supporting citations were returned by the analyzer.</EmptyEvidence>}
            </section>
          </div>
          <div className="col-lg-6">
            <section className="content-panel h-100" aria-labelledby="contradicting-title">
              <SectionHeading id="contradicting-title" eyebrow="ClaimAnalysis citations" title="Contradicting evidence" className="panel-heading" />
              {contradicting.length ? contradicting.map((item) => <EvidenceCard key={item.evidence_id} item={item} kind="contradicting" />) : <EmptyEvidence>No contradicting citations were returned by the analyzer.</EmptyEvidence>}
            </section>
          </div>
          {!!analysis.uncertain_evidence?.length && (
            <div className="col-12">
              <section className="content-panel" aria-labelledby="uncertain-title">
                <SectionHeading id="uncertain-title" eyebrow="ClaimAnalysis citations" title="Uncertain evidence" className="panel-heading" />
                {analysis.uncertain_evidence.map((item) => (
                  <EvidenceCard key={item.evidence_id} item={item} kind="uncertain" />
                ))}
              </section>
            </div>
          )}
        </div>

        <section className="content-panel mt-4" aria-labelledby="uploaded-policy-title">
          <SectionHeading id="uploaded-policy-title" eyebrow="Source category 1" title="User-uploaded policy evidence" />
          {uploadedPolicyEvidence.length ? (
            <div className="row g-3 mb-4">
              {uploadedPolicyEvidence.map((item, index) => (
                <div className="col-md-6" key={`${item.clause_ref || item.kind}-${item.page}-${index}`}>
                  <article className="detail-card">
                    <div className="detail-card-heading">
                      <strong>{item.clause_ref || item.kind}</strong>
                      <span className="source-page">
                        {item.page ? `Page ${item.page}` : "Page not identified"}
                      </span>
                    </div>
                    <p>Source: User-uploaded policy</p>
                    {item.verbatim && <blockquote>{item.verbatim}</blockquote>}
                  </article>
                </div>
              ))}
            </div>
          ) : <EmptyEvidence>No policy clauses were extracted from the user-uploaded policy.</EmptyEvidence>}
          <SectionHeading id="clauses-title" eyebrow="Clause matching" title="Cited clause review" />
          {policyClauses.length ? (
            <div className="row g-3">
              {policyClauses.map((clause, index) => (
                <div className="col-md-6" key={`${clause.clause_number}-${index}`}>
                  <article className="detail-card">
                    <div className="detail-card-heading"><strong>Clause {clause.clause_number}</strong><span className={clause.found_in_policy ? "status-found" : "status-not-found"}>{clause.found_in_policy ? "Matched in policy" : "Not found in supplied policy"}</span></div>
                    {clause.policy_wording && <blockquote>{clause.policy_wording}</blockquote>}
                    <p>{clause.assessment}</p>
                  </article>
                </div>
              ))}
            </div>
          ) : <EmptyEvidence>No policy clause reviews were returned.</EmptyEvidence>}
        </section>

        <section className="content-panel mt-4" aria-labelledby="insurer-policy-kb-title">
          <SectionHeading id="insurer-policy-kb-title" eyebrow="Source category 2" title="Insurer policy knowledge-base evidence" />
          {evidencePack.policy_kb_applicability_status === "matched" ? (
            <p className="source-caution">
              A unique policy-KB version matched the uploaded insurer, product, UIN, and policy start date.
            </p>
          ) : evidencePack.policy_kb_applicability_status === "requires_human_verification" ? (
            <div className="inline-warning">
              <strong>Human verification required:</strong> {evidencePack.policy_kb_verification_reason}
              No insurer policy-KB version was selected for this investigation.
            </div>
          ) : evidencePack.policy_kb_verification_reason ? (
            <div className="inline-warning">
              <strong>No matching insurer policy-KB version:</strong> {evidencePack.policy_kb_verification_reason}
            </div>
          ) : null}
          <KnowledgeEvidenceCards items={insurerPolicyKb} label="Insurer policy knowledge-base evidence" />
        </section>

        <section className="content-panel mt-4" aria-labelledby="regulatory-title">
          <SectionHeading id="regulatory-title" eyebrow="Source category 3" title="Regulatory evidence" />
          {regulatory.length ? (
            <div className="row g-3">
              {regulatory.map((item, index) => (
                <div className="col-md-6" key={`${item.source_id}-${index}`}>
                  <article className="detail-card regulatory-card">
                    <div className="regulatory-meta">{item.authority} · {item.confidence} confidence · {item.pages}</div>
                    <h3>{item.title}</h3>
                    <p>Source ID: {item.source_id}</p>
                    {item.section_label && <div className="source-page">{item.section_label}</div>}
                    <blockquote>{item.text}</blockquote>
                    {item.effective_date && <small>Effective date as supplied: {item.effective_date}</small>}
                    <a href={item.url} target="_blank" rel="noreferrer">Verify at source ↗</a>
                  </article>
                </div>
              ))}
            </div>
          ) : <EmptyEvidence>No regulatory references were retrieved for this case.</EmptyEvidence>}
          <p className="source-caution">Source dates and retrieved text are shown as supplied. Verify current applicability on the original source.</p>
        </section>

        <section className="content-panel mt-4" aria-labelledby="ombudsman-title">
          <SectionHeading id="ombudsman-title" eyebrow="Source category 4" title="Ombudsman decision evidence" />
          <KnowledgeEvidenceCards items={ombudsmanDecisions} label="Ombudsman decision evidence" />
          <p className="source-caution">
            These are retrieved decision documents, shown separately from regulations and policy wordings.
            Check the original decision and its case-specific context.
          </p>
        </section>

        <div className="row g-4 mt-0">
          <div className="col-lg-6">
            <MissingInformationPanel
              letter={letter}
              policy={policy}
              analysis={analysis}
              investigation={investigation}
            />
          </div>
          <div className="col-lg-6">
            <section className="content-panel h-100" aria-labelledby="warnings-title">
              <SectionHeading id="warnings-title" eyebrow="Review notes" title="Warnings and retrieval status" />
              {warningItems.length || evidencePack.not_found_topics?.length ? (
                <ul className="review-list warning-list">
                  {warningItems.map((item, index) => <li key={`${item}-${index}`}>{item}</li>)}
                  {evidencePack.not_found_topics?.map((item) => <li key={item.topic}><strong>{item.topic}:</strong> {item.reason}</li>)}
                </ul>
              ) : <EmptyEvidence>No additional warnings were returned by the modules.</EmptyEvidence>}
            </section>
          </div>
        </div>

        <div className="results-bottom-cta">
          <div><strong>Want to prepare a draft?</strong><span>Review every placeholder and source before deciding what to send.</span></div>
          <Link className="btn btn-primary" to="/investigation/appeal">Generate appeal draft</Link>
        </div>
      </div>
    </section>
  );
}
