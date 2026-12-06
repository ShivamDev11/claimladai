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

const missingReasonLabels = {
  required_for_workflow: "Required for this workflow",
  not_applicable: "Not applicable",
  not_in_source: "Not available in the source",
  unreadable_or_uncertain: "Unreadable or uncertain",
};

const missingReasonClasses = {
  required_for_workflow: "status-awaiting",
  not_applicable: "status-not-applicable",
  not_in_source: "status-not-found",
  unreadable_or_uncertain: "status-awaiting",
};

function display(value, fallback = "Not extracted") {
  return value === null || value === undefined || value === "" ? fallback : value;
}

function extractClauseReference(value) {
  if (typeof value !== "string") return null;
  return value.match(/\d+(?:\.\d+)+/)?.[0] || null;
}

function historicalPolicyClauses(policy) {
  if (!policy) return [];
  return [
    ...(policy.waiting_periods || []),
    ...(policy.exclusions || []),
    ...(policy.sub_limits || []),
    ...(policy.co_payments || []),
  ];
}

function missingFieldDetail(result, field) {
  return result?.missing_fields?.find((item) => item.field === field)?.detail || null;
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
  const structuredMissing = result?.missing_fields?.find((item) => item.field === field);
  if (structuredMissing) {
    return {
      label: missingReasonLabels[structuredMissing.reason] || "Missing or uncertain",
      className: missingReasonClasses[structuredMissing.reason] || "status-awaiting",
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
  const structuredReaderFields = [
    ...(letter?.missing_fields || []).map((item) => ({ document: "Letter", ...item })),
    ...(policy?.missing_fields || []).map((item) => ({ document: "Policy", ...item })),
  ];
  const structuredFieldKeys = new Set(
    structuredReaderFields.map(({ document, field }) => `${document}-${field}`),
  );
  const otherReaderFields = [
    ...structuredReaderFields,
    ...(letter?.unreadable_or_missing || [])
      .filter((field) => !structuredFieldKeys.has(`Letter-${field}`))
      .map((field) => ({
        document: "Letter",
        field,
        reason: "unreadable_or_uncertain",
      })),
    ...(policy?.unreadable_or_missing || [])
      .filter((field) => !structuredFieldKeys.has(`Policy-${field}`))
      .map((field) => ({
        document: "Policy",
        field,
        reason: "unreadable_or_uncertain",
      })),
  ].filter(({ field }) => !knownFields.has(field));
  const representedReaderInformation = new Set(
    otherReaderFields.map(({ document, field }) => (
      `${document} field: ${field.replaceAll("_", " ")}`
    )),
  );
  const otherMissing = [
    ...(analysis?.missing_information || []).map((item) => ({
      information: item.information,
      detail: item.why_it_could_change_assessment,
    })).filter((item) => !representedReaderInformation.has(item.information)),
    ...(investigation.missingInformation || [])
      .filter((item) => (
        !item.toLowerCase().includes("renewal/portability history")
        && !representedReaderInformation.has(item)
      ))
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
          detail={letter?.rejected_amount_verbatim || missingFieldDetail(letter, "rejected_amount")}
        />
        <InformationItem
          label="Appeal deadline"
          value={letter?.deadline_mentioned_in_letter || null}
          status={deadlineStatus}
          detail={missingFieldDetail(letter, "deadline_mentioned_in_letter")
            || letter?.appeal_or_grievance_info_mentioned
            || null}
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
          detail={missingFieldDetail(policy, "continuous_coverage_years")
            || "Verify against renewal and portability records, including any gaps."}
        />
        {otherReaderFields.map(({ document, field, reason, detail }) => (
          <InformationItem
            key={`${document}-${field}`}
            label={`${document} field: ${field.replaceAll("_", " ")}`}
            status={{
              label: missingReasonLabels[reason] || "Missing or uncertain",
              className: missingReasonClasses[reason] || "status-awaiting",
            }}
            detail={detail || "The reader marked this field as unavailable or uncertain."}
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

function HistoricalAwardResults({ investigation, award }) {
  const policy = investigation.policy;
  const verified = investigation.policy_compatibility === "verified_match";
  const awardClauseReference = extractClauseReference(award.award_clause_reference);
  const uploadedPolicyClauses = historicalPolicyClauses(policy);
  const exactHistoricalClauseMatch = awardClauseReference
    ? uploadedPolicyClauses.some((item) => extractClauseReference(item.clause_ref || item.title) === awardClauseReference)
    : false;
  return (
    <section className="page-section results-section">
      <div className="container app-container">
        <div className="results-header">
          <div>
            <div className="eyebrow">Historical Ombudsman case analysis</div>
            <h1>Historical award details</h1>
            <p>Extracted from the award. This is a record of a past decision, not a new claim assessment or legal advice.</p>
          </div>
        </div>
        <AgentActivity investigation={investigation} />
        {award.extraction_warning && (
          <div className="inline-warning mt-3">
            <strong>Extraction coverage warning:</strong> {award.extraction_warning}
          </div>
        )}

        <section className="overview-panel" aria-labelledby="historical-case-title">
          <div className="panel-title-row"><span className="panel-icon icon-blue">⌕</span><div><div className="eyebrow">Case details</div><h2 id="historical-case-title">Award reference</h2></div></div>
          <div className="overview-grid">
            <div><span>Ombudsman centre</span><strong>{display(award.ombudsman_centre)}</strong></div>
            <div><span>Case/reference number</span><strong>{display(award.case_reference_number)}</strong></div>
            <div><span>Complainant</span><strong>{display(award.complainant)}</strong></div>
            <div><span>Insurer</span><strong>{display(award.insurer_name)}</strong></div>
            <div><span>Policy type</span><strong>{display(award.policy_type)}</strong></div>
            <div><span>Award date</span><strong>{display(award.award_date)}</strong></div>
          </div>
        </section>

        <section className="content-panel mt-4" aria-labelledby="historical-dispute-title">
          <SectionHeading id="historical-dispute-title" eyebrow="Dispute summary" title="Dispute and treatment" />
          <p>{display(award.dispute_summary)}</p>
          <p><strong>Treatment details:</strong> {display(award.treatment_details)}</p>
          <p><strong>Treatment date:</strong> {display(award.treatment_date)}</p>
        </section>

        <div className="row g-4 mt-0">
          <div className="col-lg-6">
            <section className="content-panel h-100" aria-labelledby="insurer-reasoning-title">
              <SectionHeading id="insurer-reasoning-title" eyebrow="Insurer's reasoning" title="Repudiation reason" />
              <p>{display(award.repudiation_reason)}</p>
            </section>
          </div>
          <div className="col-lg-6">
            <section className="content-panel h-100" aria-labelledby="ombudsman-findings-title">
              <SectionHeading id="ombudsman-findings-title" eyebrow="Ombudsman's findings" title="Findings" />
              <p>{display(award.ombudsman_findings)}</p>
            </section>
          </div>
        </div>

        <section className="assessment-panel mt-4" aria-labelledby="historical-decision-title">
          <div className="panel-title-row"><span className="panel-icon icon-amber">✳</span><div><div className="eyebrow">Final decision</div><h2 id="historical-decision-title">Award outcome</h2></div></div>
          <p>{display(award.final_decision)}</p>
        </section>

        {award.award_quoted_clause && (
          <section className="content-panel mt-4" aria-labelledby="award-clause-title">
            <SectionHeading id="award-clause-title" eyebrow="Quoted in the award" title="Award's own policy clause reference" />
            {award.award_clause_reference && <p>Clause reference: {award.award_clause_reference}</p>}
            <blockquote>{award.award_quoted_clause}</blockquote>
            <div className="source-page">{award.award_clause_page ? `Page ${award.award_clause_page}` : "Page not identified"} · Quoted by the award; not independently verified against the uploaded policy.</div>
          </section>
        )}

        <section className="content-panel mt-4" aria-labelledby="historical-evidence-title">
          <SectionHeading id="historical-evidence-title" eyebrow="Source references" title="Evidence from the award" />
          {award.supporting_evidence?.length ? award.supporting_evidence.map((item, index) => (
            <article className="evidence-card" key={`${item.source}-${item.page}-${index}`}>
              <div className="evidence-card-top">
                <span className="source-page">{item.source}</span>
                <span className="source-page">{item.page ? `Page ${item.page}` : "Page not identified"}</span>
              </div>
              <blockquote>{item.excerpt}</blockquote>
            </article>
          )) : <EmptyEvidence>No page-level evidence references were extracted from the award.</EmptyEvidence>}
        </section>

        <section className="content-panel mt-4" aria-labelledby="policy-compatibility-title">
          <SectionHeading id="policy-compatibility-title" eyebrow="Independent policy evidence" title="Policy compatibility" />
          {verified ? (
            <p className="source-caution">The award's explicit version identifier and treatment date fall within the uploaded policy's stated validity interval. Its clauses remain separate from clauses quoted by the award.</p>
          ) : (
            <div className="inline-warning">
              <strong>{investigation.policy_compatibility === "mismatch" ? "Policy version mismatch:" : "Policy compatibility not verified:"}</strong>{" "}
              {investigation.policy_compatibility_warning || "The uploaded policy cannot be established as the version applicable to this historical award."}
            </div>
          )}
          <p className="source-caution">
            {exactHistoricalClauseMatch
              ? "An exact clause reference also appears in the uploaded policy, but it still remains separate uploaded-policy evidence unless historical version compatibility is independently verified."
              : "No matching historical clause has been verified in the uploaded policy. Similar numbering, including longer clause numbers, is not treated as the same clause."}
          </p>
          {policy ? (
            <div className="detail-card mt-3">
              <h3>Uploaded policy evidence (separate source)</h3>
              <p>{display(policy.insurer_name)} · {display(policy.product_name)} · UIN {display(policy.uin)}</p>
              <p>Version: {display(policy.version_label)} · Validity: {display(policy.version_effective_date)} to {display(policy.version_end_date)}</p>
              {uploadedPolicyClauses.length ? uploadedPolicyClauses.map((item, index) => (
                <div key={`${item.clause_ref}-${index}`}>
                  <strong>{item.clause_ref || item.title}</strong>
                  {item.page && <span className="source-page"> · Page {item.page}</span>}
                  <blockquote>{item.verbatim}</blockquote>
                </div>
              )) : <EmptyEvidence>No policy clauses were extracted from the separately uploaded policy.</EmptyEvidence>}
            </div>
          ) : <EmptyEvidence>No policy wording was supplied.</EmptyEvidence>}
        </section>

        <Link className="btn btn-outline-secondary mt-4" to="/investigation/new">Start another investigation</Link>
      </div>
    </section>
  );
}

export default function ResultsPage() {
  const { investigation } = useInvestigation();
  if (!investigation) return <Navigate to="/investigation/new" replace />;

  const { letter, policy, evidencePack, analysis } = investigation;
  if (investigation.historical_award) {
    return (
      <HistoricalAwardResults
        investigation={investigation}
        award={investigation.historical_award}
      />
    );
  }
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

        {!investigation.evidenceConflicts?.length && (
          <div className="results-bottom-cta">
            <div><strong>Want to prepare a draft?</strong><span>Review every placeholder and source before deciding what to send.</span></div>
            <Link className="btn btn-primary" to="/investigation/appeal">Generate appeal draft</Link>
          </div>
        )}
      </div>
    </section>
  );
}
