import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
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
    screen.getByLabelText("Claim rejection letter"),
    new File(["synthetic letter"], "rejection.pdf", { type: "application/pdf" }),
  );
  await user.upload(
    screen.getByLabelText("Health insurance policy"),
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

    const rejectionInput = screen.getByLabelText("Claim rejection letter");
    await user.upload(rejectionInput, new File(["letter"], "rejection.pdf", { type: "application/pdf" }));
    expect(screen.getByText("rejection.pdf")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /remove claim rejection letter/i }));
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
    expect(screen.getAllByRole("alert")).toHaveLength(2);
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
});
