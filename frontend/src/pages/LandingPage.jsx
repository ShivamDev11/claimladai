import { Link } from "react-router-dom";
import SectionHeading from "../components/SectionHeading.jsx";

const steps = [
  ["01", "Share the documents", "Add your claim rejection letter and policy PDF."],
  ["02", "Review the analysis", "See extracted details, retrieved evidence, and an AI-assisted assessment."],
  ["03", "Prepare a draft", "Create an appeal letter draft to review and edit before you decide what to do."],
];

export default function LandingPage() {
  return (
    <>
      <section className="hero-section">
        <div className="container app-container">
          <div className="row align-items-center g-5">
            <div className="col-lg-7">
              <div className="eyebrow hero-eyebrow"><span className="eyebrow-dot" /> A clearer way forward</div>
              <h1>When a claim is rejected, <span>understand your next step.</span></h1>
              <p className="hero-copy">
                Bring your rejection letter and policy together. ClaimLadai helps
                you review what they say, find related evidence, and prepare a
                draft for your own review.
              </p>
              <div className="d-flex flex-wrap gap-3 align-items-center">
                <Link className="btn btn-primary btn-lg" to="/investigation/new">
                  Start an investigation <span aria-hidden="true">→</span>
                </Link>
                <Link className="text-link" to="/about">See how it works</Link>
              </div>
              <div className="hero-footnote">
                <span aria-hidden="true">◈</span> Preliminary guidance, with sources and uncertainty in view.
              </div>
            </div>
            <div className="col-lg-5">
              <div className="hero-visual" aria-label="Illustration of the investigation process">
                <div className="visual-topline"><span className="status-pulse" /> YOUR REVIEW, AT YOUR PACE</div>
                <div className="visual-card document-card">
                  <span className="document-icon">PDF</span>
                  <div><strong>Rejection letter</strong><small>Reason and claim details</small></div>
                  <span className="check-mark">✓</span>
                </div>
                <div className="visual-connector" />
                <div className="visual-card evidence-card">
                  <span className="evidence-icon">✳</span>
                  <div><strong>Evidence &amp; assessment</strong><small>Policy · retrieved sources · review flags</small></div>
                </div>
                <div className="visual-connector" />
                <div className="visual-card draft-card">
                  <span className="draft-icon">✎</span>
                  <div><strong>Appeal letter draft</strong><small>Nothing is sent automatically</small></div>
                </div>
                <div className="visual-stamp">HUMAN REVIEW<br />REQUIRED</div>
              </div>
            </div>
          </div>
        </div>
      </section>

      <section className="section-pad">
        <div className="container app-container">
          <SectionHeading eyebrow="A simple process" title="From rejection to a more informed conversation">
            Keep the documents, evidence, and next-step draft together in one review flow.
          </SectionHeading>
          <div className="row g-4 mt-2">
            {steps.map(([number, title, body]) => (
              <div className="col-md-4" key={number}>
                <article className="step-card h-100">
                  <div className="step-number">{number}</div>
                  <h3>{title}</h3>
                  <p>{body}</p>
                </article>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section className="capabilities-section section-pad">
        <div className="container app-container">
          <div className="row align-items-center g-5">
            <div className="col-lg-5">
              <SectionHeading eyebrow="Built for review" title="Understand the material, not just a verdict.">
                See what the documents and retrieved sources contain, and where more information may be needed.
              </SectionHeading>
            </div>
            <div className="col-lg-7">
              <div className="capability-grid">
                <div className="capability-item"><span className="capability-symbol blue">01</span><div><h3>Document details</h3><p>Extracted claim and policy information, with unreadable fields called out.</p></div></div>
                <div className="capability-item"><span className="capability-symbol green">02</span><div><h3>Evidence in context</h3><p>Supporting and contradicting material, policy clauses, source pages, and warnings.</p></div></div>
                <div className="capability-item"><span className="capability-symbol amber">03</span><div><h3>Human-reviewed draft</h3><p>Generate, edit, copy, or download a plain-text draft only when you choose.</p></div></div>
                <div className="capability-item"><span className="capability-symbol rose">04</span><div><h3>Clear limitations</h3><p>Preliminary AI output is not legal advice and cannot guarantee a claim outcome.</p></div></div>
              </div>
            </div>
          </div>
        </div>
      </section>

      <section className="privacy-section section-pad">
        <div className="container app-container">
          <div className="privacy-card">
            <div className="privacy-icon" aria-hidden="true">⌑</div>
            <div>
              <div className="eyebrow">Please read before uploading</div>
              <h2>Your documents are sent to the configured AI service.</h2>
              <p>
                The app does not retain uploaded files. FastAPI&apos;s multipart
                parser may temporarily spool larger uploads to the server&apos;s
                system temp directory; upload streams are closed after a
                bounded read. Extraction results are held in process memory.
                Documents are sent to the configured Gemini service. Review
                your provider&apos;s data-handling terms and only upload
                documents you are permitted to share.
              </p>
            </div>
          </div>
        </div>
      </section>

      <section className="final-cta">
        <div className="container app-container d-flex flex-column flex-md-row align-items-md-center justify-content-between gap-4">
          <div><div className="eyebrow">Ready when you are</div><h2>Start with the documents you have.</h2></div>
          <Link className="btn btn-light btn-lg" to="/investigation/new">Start an investigation <span aria-hidden="true">→</span></Link>
        </div>
      </section>
    </>
  );
}
