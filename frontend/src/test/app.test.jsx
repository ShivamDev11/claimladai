import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import App from "../App.jsx";
import {
  analysis,
  evidencePack,
  generatedAppeal,
  jsonResponse,
  letterResult,
  orchestratedInvestigation,
  policyResult,
} from "./fixtures.js";

function installSuccessfulBackend(analysisResult = analysis, investigationOverrides = {}) {
  const fetchMock = vi.fn(async (url) => {
    const path = new URL(url).pathname;
    if (path === "/orchestrator/investigate") {
      return jsonResponse({ ...orchestratedInvestigation, ...investigationOverrides, analysis: analysisResult });
    }
    if (path === "/orchestrator/investigations/investigation-184/generate-appeal") {
      return jsonResponse({ ...orchestratedInvestigation, appeal: generatedAppeal });
    }
    if (path === "/orchestrator/investigations/investigation-184/resume") {
      return jsonResponse({ ...orchestratedInvestigation, analysis: analysisResult });
    }
    throw new Error(`Unexpected request: ${path}`);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

async function uploadDocuments(user) {
  await user.upload(
    screen.getByLabelText("Claim Rejection Letter or Ombudsman Award"),
    new File(["synthetic letter"], "rejection.pdf", { type: "application/pdf" }),
  );
  await user.upload(
    screen.getByLabelText("Health Insurance Policy (Optional)"),
    new File(["synthetic policy"], "policy.pdf", { type: "application/pdf" }),
  );
}

beforeEach(() => {
  window.history.replaceState({}, "", "/");
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("ClaimLadai user journey", () => {
  it("renders the landing page and navigation", () => {
    render(<App />);

    expect(screen.getByRole("heading", { name: /when a claim is rejected/i })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: /start an investigation/i })[0]).toHaveAttribute("href", "/investigation/new");
    expect(screen.getByText(/configured Gemini service/i)).toBeInTheDocument();
    expect(screen.getAllByText(/not legal advice/i).length).toBeGreaterThan(0);
  });

  it("selects and removes files, and explains invalid files", async () => {
    const user = userEvent.setup();
    render(<App />);
    await user.click(screen.getByRole("link", { name: /new investigation/i }));

    const rejectionInput = screen.getByLabelText("Claim Rejection Letter or Ombudsman Award");
    await user.upload(rejectionInput, new File(["letter"], "rejection.pdf", { type: "application/pdf" }));
    expect(screen.getByText("rejection.pdf")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /remove claim rejection letter or ombudsman award/i }));
    expect(screen.queryByText("rejection.pdf")).not.toBeInTheDocument();

    fireEvent.change(rejectionInput, {
      target: { files: [new File(["data"], "unsupported.docx")] },
    });
    expect(screen.getByRole("alert")).toHaveTextContent(/PDF, JPG, JPEG, or PNG/);
    expect(screen.getByRole("button", { name: /start investigation/i })).toBeEnabled();
  });

  it("explains all five backend stages", async () => {
    const user = userEvent.setup();
    render(<App />);
    await user.click(screen.getAllByRole("link", { name: /how it works/i })[0]);

    for (const stage of [
      "Document Reader",
      "Knowledge Base",
      "Evidence Retriever",
      "AI Claim Analyzer",
      "Appeal Letter Generator",
    ]) {
      expect(screen.getByRole("heading", { name: stage })).toBeInTheDocument();
    }
    expect(screen.getByText(/not legal or medical advice/i)).toBeInTheDocument();
  });

  it("toggles the responsive navigation accessibly", async () => {
    const user = userEvent.setup();
    render(<App />);
    const menuButton = screen.getByRole("button", { name: /toggle navigation/i });

    expect(menuButton).toHaveAttribute("aria-expanded", "false");
    await user.click(menuButton);
    expect(menuButton).toHaveAttribute("aria-expanded", "true");
  });

  it("blocks missing documents and reports a backend connection failure", async () => {
    const user = userEvent.setup();
    render(<App />);
    await user.click(screen.getByRole("link", { name: /new investigation/i }));
    await user.click(screen.getByRole("button", { name: /start investigation/i }));
    expect(screen.getAllByRole("alert")).toHaveLength(1);
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("offline")));
    await uploadDocuments(user);
    await user.click(screen.getByRole("button", { name: /start investigation/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/Could not connect to the ClaimLadai backend/);
    expect(screen.getByRole("button", { name: /start investigation/i })).toBeEnabled();
  });

  it("completes a real-contract upload flow, renders evidence, and creates a reviewable appeal on request", async () => {
    const user = userEvent.setup();
    const fetchMock = installSuccessfulBackend();
    render(<App />);
    await user.click(screen.getAllByRole("link", { name: /start an investigation/i })[0]);
    await uploadDocuments(user);

    await user.click(screen.getByRole("button", { name: /start investigation/i }));
    expect(await screen.findByRole("heading", { name: /your documents, brought together/i })).toBeInTheDocument();
    expect(screen.getByText("Example Health")).toBeInTheDocument();
    expect(screen.getByText("More information may be needed")).toBeInTheDocument();
    expect(screen.getByText("The available documents do not resolve every question.")).toBeInTheDocument();
    expect(screen.getByText("The insurer requested additional material.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /agent activity & investigation timeline/i })).toBeInTheDocument();
    expect(screen.getByText("Preliminary assessment validated")).toBeInTheDocument();
    expect(screen.getByText("Rejected amount").closest("li")).toHaveTextContent("Not found in supplied documents");
    expect(screen.getByText("Appeal deadline").closest("li")).toHaveTextContent("Not found in supplied documents");
    expect(screen.getByText("Policyholder details").closest("li")).toHaveTextContent("Awaiting user confirmation");
    expect(screen.getByText("Renewal/portability history").closest("li")).toHaveTextContent("Not found in supplied documents");
    expect(screen.getByText("A detailed claim calculation").closest("li")).toHaveTextContent("Missing or unverified");
    expect(screen.getByText(/Not applicable.*only when the supplied source explicitly says so/i)).toBeInTheDocument();
    expect(screen.getAllByText("Example wording from supplied policy.").length).toBe(2);
    expect(screen.getByText("Source text shown for review.")).toBeInTheDocument();
    expect(screen.getByText("A detailed claim calculation")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls.some(([url]) => new URL(url).pathname.endsWith("/generate-appeal"))).toBe(false);

    await user.click(screen.getByRole("link", { name: /prepare appeal draft/i }));
    expect(await screen.findByRole("heading", { name: /a draft for you to review/i })).toBeInTheDocument();
    await user.click(screen.getAllByRole("button", { name: /generate appeal draft/i })[0]);
    expect(await screen.findByTestId("letter-preview")).toHaveValue(
      generatedAppeal.plain_text_letter,
    );
    expect(screen.getByText("Add your contact details.")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("renders historical award fields separately and warns when policy compatibility is unknown", async () => {
    const user = userEvent.setup();
    const historicalAward = {
      document_type: "INSURANCE_OMBUDSMAN_AWARD",
      ombudsman_centre: "Synthetic centre",
      case_reference_number: "SYN-REF-01",
      complainant: "Synthetic complainant",
      insurer_name: "Synthetic insurer",
      policy_type: "Health insurance",
      dispute_summary: "Synthetic dispute summary",
      treatment_details: "Synthetic treatment details",
      treatment_date: "2010-03-01",
      repudiation_reason: "Synthetic insurer reasoning",
      award_quoted_clause: "Synthetic clause quoted in award",
      award_clause_reference: "Clause X",
      award_clause_page: 4,
      ombudsman_findings: "Synthetic findings",
      final_decision: "Synthetic final decision",
      award_date: "2011-06-01",
      supporting_evidence: [{
        source: "Historical award",
        page: 5,
        excerpt: "Synthetic source excerpt",
      }],
    };
    const historicalEvents = [
      {
        event_id: "hist-start",
        investigation_id: "investigation-184",
        agent_name: "DOCUMENT_AGENT",
        action: "read_rejection_letter",
        decision: "Read historical Ombudsman award",
        reason: "Synthetic historical award timeline entry.",
        status: "STARTED",
        timestamp: "2026-01-01T10:00:00Z",
        metadata: { document_type: "INSURANCE_OMBUDSMAN_AWARD" },
      },
      {
        event_id: "hist-complete",
        investigation_id: "investigation-184",
        agent_name: "DOCUMENT_AGENT",
        action: "read_rejection_letter",
        decision: "Read historical Ombudsman award",
        reason: "Synthetic historical award extraction validated.",
        status: "COMPLETED",
        timestamp: "2026-01-01T10:01:00Z",
        metadata: { document_type: "INSURANCE_OMBUDSMAN_AWARD" },
      },
    ];
    installSuccessfulBackend(analysis, {
      historical_award: historicalAward,
      letter: null,
      policy: {
        insurer_name: "Synthetic insurer",
        product_name: "Synthetic policy",
        uin: "SYN-UIN-2023",
        version_label: "2023 wording",
        version_effective_date: null,
        version_end_date: null,
        waiting_periods: [],
        exclusions: [{
          title: "Synthetic modern exclusion",
          clause_ref: "4.4.24",
          page: 18,
          verbatim: "Synthetic uploaded-policy Clause 4.4.24 wording.",
        }],
        sub_limits: [],
        co_payments: [],
      },
      evidence_pack: null,
      policy_compatibility: "unverified",
      policy_compatibility_warning: "Synthetic compatibility warning.",
      events: historicalEvents,
    });

    render(<App />);
    await user.click(screen.getAllByRole("link", { name: /start an investigation/i })[0]);
    await user.upload(
      screen.getByLabelText("Claim Rejection Letter or Ombudsman Award"),
      new File(["synthetic award"], "award.pdf", { type: "application/pdf" }),
    );
    await user.click(screen.getByRole("button", { name: /start investigation/i }));

    expect(await screen.findByRole("heading", { name: "Historical award details" })).toBeInTheDocument();
    expect(screen.getByText("Synthetic dispute summary")).toBeInTheDocument();
    expect(screen.getByText("Synthetic insurer reasoning")).toBeInTheDocument();
    expect(screen.getByText("Synthetic findings")).toBeInTheDocument();
    expect(screen.getByText("Synthetic final decision")).toBeInTheDocument();
    expect(screen.getByText("Synthetic source excerpt")).toBeInTheDocument();
    expect(screen.getByText("Synthetic clause quoted in award")).toBeInTheDocument();
    expect(screen.getByText("Synthetic uploaded-policy Clause 4.4.24 wording.")).toBeInTheDocument();
    expect(screen.getByText(/Synthetic compatibility warning/)).toBeInTheDocument();
    expect(screen.getAllByText("Read historical Ombudsman award")).toHaveLength(2);
    expect(screen.getByText(/No matching historical clause has been verified in the uploaded policy/i)).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Preliminary review" })).not.toBeInTheDocument();
  });

  it("shows a standard rejection-letter activity label in the investigation timeline", async () => {
    const user = userEvent.setup();
    installSuccessfulBackend(analysis, {
      events: [{
        event_id: "letter-read",
        investigation_id: "investigation-184",
        agent_name: "DOCUMENT_AGENT",
        action: "read_rejection_letter",
        decision: "Read insurer rejection letter",
        reason: "Synthetic rejection-letter timeline entry.",
        status: "COMPLETED",
        timestamp: "2026-01-01T10:00:00Z",
        metadata: { document_type: "rejection_letter" },
      }],
    });

    render(<App />);
    await user.click(screen.getAllByRole("link", { name: /start an investigation/i })[0]);
    await uploadDocuments(user);
    await user.click(screen.getByRole("button", { name: /start investigation/i }));

    expect(await screen.findByText("Read insurer rejection letter")).toBeInTheDocument();
  });

  it("shows a policy-document activity label in the investigation timeline", async () => {
    const user = userEvent.setup();
    installSuccessfulBackend(analysis, {
      events: [{
        event_id: "policy-read",
        investigation_id: "investigation-184",
        agent_name: "DOCUMENT_AGENT",
        action: "extract_policy",
        decision: "Read health insurance policy",
        reason: "Synthetic policy timeline entry.",
        status: "COMPLETED",
        timestamp: "2026-01-01T10:00:00Z",
        metadata: { document_type: "HEALTH_INSURANCE_POLICY" },
      }],
    });

    render(<App />);
    await user.click(screen.getAllByRole("link", { name: /start an investigation/i })[0]);
    await uploadDocuments(user);
    await user.click(screen.getByRole("button", { name: /start investigation/i }));

    expect(await screen.findByText("Read health insurance policy")).toBeInTheDocument();
  });

  it("shows why the orchestrator paused and resumes when the user supplies an updated policy", async () => {
    const user = userEvent.setup();
    const paused = {
      ...orchestratedInvestigation,
      status: "awaiting_user_input",
      current_agent: "ORCHESTRATOR",
      next_action: "Wait for the user to provide the required fields.",
      missing_information: ["Renewal/portability history (continuous coverage years)"],
      evidence_pack: null,
      analysis: null,
    };
    const fetchMock = vi.fn(async (url) => {
      const path = new URL(url).pathname;
      if (path === "/orchestrator/investigate") return jsonResponse(paused);
      if (path.endsWith("/resume")) return jsonResponse(orchestratedInvestigation);
      throw new Error(`Unexpected request: ${path}`);
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    await user.click(screen.getAllByRole("link", { name: /start an investigation/i })[0]);
    await uploadDocuments(user);
    await user.click(screen.getByRole("button", { name: /start investigation/i }));

    expect(await screen.findByText(/Waiting for updated information/i)).toBeInTheDocument();
    expect(screen.getByText("Renewal/portability history (continuous coverage years)")).toBeInTheDocument();
    await user.upload(
      screen.getByLabelText("Updated policy document"),
      new File(["updated policy"], "policy.pdf", { type: "application/pdf" }),
    );
    await user.click(screen.getByRole("button", { name: /resume investigation/i }));

    expect(await screen.findByRole("heading", { name: /your documents, brought together/i })).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("labels a possibly unsupported rejection consistently with its outcome", async () => {
    const user = userEvent.setup();
    installSuccessfulBackend({
      ...analysis,
      assessment: {
        ...analysis.assessment,
        outcome: "POSSIBLY_UNSUPPORTED",
      },
    });

    render(<App />);
    await user.click(screen.getAllByRole("link", { name: /start an investigation/i })[0]);
    await uploadDocuments(user);
    await user.click(screen.getByRole("button", { name: /start investigation/i }));

    expect(await screen.findByText("Rejection may be unsupported")).toBeInTheDocument();
  });

  it("shows unreadable amounts as awaiting confirmation and extracted continuity history", async () => {
    const user = userEvent.setup();
    installSuccessfulBackend(analysis, {
      letter: {
        ...letterResult,
        rejected_amount: null,
        deadline_mentioned_in_letter: "Not applicable",
        unreadable_or_missing: ["rejected_amount"],
      },
      policy: {
        ...policyResult,
        continuous_coverage_years: 2.5,
      },
    });
    render(<App />);
    await user.click(screen.getAllByRole("link", { name: /start an investigation/i })[0]);
    await uploadDocuments(user);
    await user.click(screen.getByRole("button", { name: /start investigation/i }));

    expect(await screen.findByRole("heading", { name: /your documents, brought together/i })).toBeInTheDocument();
    expect(screen.getByText("Rejected amount").closest("li")).toHaveTextContent("Awaiting user confirmation");
    expect(screen.getByText("Appeal deadline").closest("li")).toHaveTextContent("Not applicable (reader-extracted; verify source)");
    expect(screen.getByText("Renewal/portability history").closest("li")).toHaveTextContent("2.5 years of continuous coverage extracted");
    expect(screen.getByText("Renewal/portability history").closest("li")).toHaveTextContent("Found in supplied documents");
  });

  it("distinguishes structured missing-field reasons in an incomplete investigation", async () => {
    const user = userEvent.setup();
    installSuccessfulBackend(null, {
      status: "awaiting_user_input",
      letter: {
        ...letterResult,
        rejected_amount: null,
        missing_fields: [
          { field: "rejected_amount", reason: "not_in_source" },
          {
            field: "claim_number",
            reason: "unreadable_or_uncertain",
            detail: "The identifier is blurred.",
          },
        ],
      },
      policy: {
        ...policyResult,
        missing_fields: [{
          field: "policy_number",
          reason: "not_applicable",
        }],
      },
      evidence_pack: null,
      analysis: null,
      missing_information: ["Letter field: claim number"],
    });
    render(<App />);
    await user.click(screen.getAllByRole("link", { name: /start an investigation/i })[0]);
    await uploadDocuments(user);
    await user.click(screen.getByRole("button", { name: /start investigation/i }));

    expect(await screen.findByRole("heading", { name: /your investigation needs another step/i })).toBeInTheDocument();
    const missingPanel = screen.getByRole("region", { name: "Missing information" });
    expect(screen.getByText("Rejected amount").closest("li")).toHaveTextContent("Not available in the source");
    expect(within(missingPanel).getByText("Letter field: claim number").closest("li")).toHaveTextContent("Unreadable or uncertain");
    expect(screen.getByText("The identifier is blurred.")).toBeInTheDocument();
    expect(within(missingPanel).getByText("Policy field: policy number").closest("li")).toHaveTextContent("Not applicable");
  });

  it("supports copy and download controls for the complete generated letter", async () => {
    const user = userEvent.setup();
    const fetchMock = installSuccessfulBackend();
    const writeText = vi.fn().mockResolvedValue(undefined);
    const anchorClick = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
    Object.defineProperty(URL, "createObjectURL", { configurable: true, value: vi.fn(() => "blob:test") });
    Object.defineProperty(URL, "revokeObjectURL", { configurable: true, value: vi.fn() });
    render(<App />);
    await user.click(screen.getByRole("link", { name: /new investigation/i }));
    await uploadDocuments(user);
    await user.click(screen.getByRole("button", { name: /start investigation/i }));
    await screen.findByRole("heading", { name: /your documents, brought together/i });
    await user.click(screen.getByRole("link", { name: /prepare appeal draft/i }));
    await user.click(screen.getAllByRole("button", { name: /generate appeal draft/i })[0]);
    const editableDraft = await screen.findByRole("textbox", { name: /editable appeal draft/i });
    const editedDraft = `${generatedAppeal.plain_text_letter}\nHuman edit`;
    fireEvent.change(editableDraft, { target: { value: editedDraft } });

    await user.click(screen.getByRole("button", { name: /copy letter/i }));
    expect(writeText).toHaveBeenCalledWith(editedDraft);
    expect(await screen.findByRole("status")).toHaveTextContent(/copied to your clipboard/i);

    await user.click(screen.getByRole("button", { name: /download .txt/i }));
    expect(anchorClick).toHaveBeenCalledOnce();
    expect(URL.createObjectURL).toHaveBeenCalledOnce();
    expect(URL.revokeObjectURL).not.toHaveBeenCalled();
    await new Promise((resolve) => setTimeout(resolve, 1050));
    expect(URL.revokeObjectURL).toHaveBeenCalledOnce();
    expect(screen.getByRole("status")).toHaveTextContent(/download has started/i);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("hides both appeal CTAs when evidence conflicts exist", async () => {
    const user = userEvent.setup();
    installSuccessfulBackend(analysis, {
      status: "awaiting_human_review",
      evidence_conflicts: ["Policy number differs between the supplied documents."],
    });
    render(<App />);
    await user.click(screen.getByRole("link", { name: /new investigation/i }));
    await uploadDocuments(user);
    await user.click(screen.getByRole("button", { name: /start investigation/i }));
    await screen.findByRole("heading", { name: /your documents, brought together/i });

    expect(screen.queryByRole("link", { name: /prepare appeal draft/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /generate appeal draft/i })).not.toBeInTheDocument();
  });

  it("shows both appeal CTAs when no evidence conflicts exist", async () => {
    const user = userEvent.setup();
    installSuccessfulBackend(analysis, {
      status: "completed",
      evidence_conflicts: [],
    });
    render(<App />);
    await user.click(screen.getByRole("link", { name: /new investigation/i }));
    await uploadDocuments(user);
    await user.click(screen.getByRole("button", { name: /start investigation/i }));
    await screen.findByRole("heading", { name: /your documents, brought together/i });

    expect(screen.getByRole("link", { name: /prepare appeal draft/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /generate appeal draft/i })).toBeInTheDocument();
  });
});
