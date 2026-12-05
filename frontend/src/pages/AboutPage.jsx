import { Link } from "react-router-dom";
import SectionHeading from "../components/SectionHeading.jsx";

const stages = [
  {
    number: "01",
    title: "Document Reader",
    text: "Reads a rejection letter and policy document, then extracts structured claim details and policy clauses. Fields may be missing or uncertain.",
    label: "Your uploaded documents",
  },
  {
    number: "02",
    title: "Knowledge Base",
    text: "Provides search over the regulatory and Ombudsman materials configured for this installation. Retrieved dates and source text should be checked at origin.",
    label: "Configured reference sources",
  },
  {
    number: "03",
    title: "Evidence Retriever",
    text: "Matches extracted details to policy wording and retrieves potentially relevant reference text. It organizes evidence; it does not decide the claim.",
    label: "Policy clauses · source text · facts",
  },
  {
    number: "04",
    title: "AI Claim Analyzer",
    text: "Creates a preliminary assessment using the evidence pack. Its explanation is distinct from the source evidence and needs independent review.",
    label: "Preliminary assessment",
  },
  {
    number: "05",
    title: "Appeal Letter Generator",
    text: "On request, prepares a draft based on the analysis and evidence. The draft is never submitted automatically and may contain information to complete.",
    label: "Review-required draft",
  },
];

export default function AboutPage() {
  return (
    <section className="page-section">
      <div className="container app-container narrow-container">
        <div className="page-heading">
          <div className="eyebrow">About ClaimLadai</div>
          <h1>Five modules. One reviewable process.</h1>
          <p>ClaimLadai connects existing document, evidence, analysis, and drafting services. It does not replace an insurer, regulator, lawyer, or policyholder decision.</p>
        </div>

        <div className="architecture-timeline">
          {stages.map((stage) => (
            <article className="architecture-stage" key={stage.number}>
              <div className="timeline-number">{stage.number}</div>
              <div className="timeline-card">
                <div className="timeline-card-top"><span>{stage.label}</span><span className="timeline-step">Module {stage.number}</span></div>
                <h2>{stage.title}</h2>
                <p>{stage.text}</p>
              </div>
            </article>
          ))}
        </div>

        <section className="privacy-card about-privacy">
          <div className="privacy-icon" aria-hidden="true">⌑</div>
          <div>
            <div className="eyebrow">Data handling and limitations</div>
            <h2>Know where your documents go.</h2>
            <p>
              Uploaded files are processed by the backend and sent to the
              configured Gemini service. The backend multipart parser may
              temporarily spool larger requests to the system temp directory;
              streams are closed after a bounded read. Uploaded files are not
              retained by the app; extracted results are cached in process
              memory. AI-generated content can be incomplete or incorrect.
              Review original documents and verify references before acting.
            </p>
            <p className="mb-0"><strong>This service provides preliminary AI-assisted information, not legal or medical advice. No claim outcome is promised.</strong></p>
          </div>
        </section>
        <div className="about-cta">
          <SectionHeading eyebrow="Start when you're ready" title="Bring the rejection letter and policy together." />
          <Link className="btn btn-primary" to="/investigation/new">Start an investigation <span aria-hidden="true">→</span></Link>
        </div>
      </div>
    </section>
  );
}
