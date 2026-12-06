import { afterEach, describe, expect, it, vi } from "vitest";
import {
  ApiError,
  downloadTextFile,
  generateOrchestratedAppeal,
  generateAppeal,
  resumeOrchestratedInvestigation,
  runInvestigation,
  startOrchestratedInvestigation,
  validateDocumentFile,
} from "../services/api.js";
import {
  analysis,
  evidencePack,
  letterResult,
  orchestratedInvestigation,
  policyResult,
  jsonResponse,
} from "./fixtures.js";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("document validation", () => {
  it("accepts supported rejection letters and policy PDFs", () => {
    expect(validateDocumentFile(new File(["pdf"], "letter.pdf"), "letter")).toBe("");
    expect(validateDocumentFile(new File(["pdf"], "policy.pdf"), "policy")).toBe("");
  });

  it("rejects empty, unsupported, oversized, and non-PDF policy files", () => {
    expect(validateDocumentFile(null, "letter")).toMatch(/Choose an insurance claim rejection letter/);
    expect(validateDocumentFile(new File([], "empty.pdf"), "letter")).toMatch(/empty/);
    expect(validateDocumentFile(new File(["data"], "letter.docx"), "letter")).toMatch(/PDF, JPG/);
    expect(validateDocumentFile(new File(["data"], "policy.png"), "policy")).toMatch(/PDF/);
    const oversized = new File([new Uint8Array(10 * 1024 * 1024 + 1)], "letter.pdf");
    expect(validateDocumentFile(oversized, "letter")).toMatch(/10 MB/);
  });
});

describe("appeal draft download", () => {
  it("downloads the exact editable text as a UTF-8 plain-text .txt file", async () => {
    const text = "SYNTHETIC APPEAL DRAFT\nClaim: TEST-CLAIM-18\n";
    const filename = "claimladai-appeal-draft.txt";
    const createObjectURL = vi.fn(() => "blob:synthetic-test");
    const revokeObjectURL = vi.fn();
    const NativeBlob = globalThis.Blob;
    vi.stubGlobal("Blob", vi.fn(function (parts, options) {
      return new NativeBlob(parts, options);
    }));
    Object.defineProperty(URL, "createObjectURL", { configurable: true, value: createObjectURL });
    Object.defineProperty(URL, "revokeObjectURL", { configurable: true, value: revokeObjectURL });
    const anchorClick = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function () {
      expect(this.download).toBe(filename);
    });
    vi.useFakeTimers();

    downloadTextFile(filename, text);

    const [blob] = createObjectURL.mock.calls[0];
    expect(Blob).toHaveBeenCalledWith([text], { type: "text/plain;charset=utf-8" });
    expect(blob.type).toBe("text/plain;charset=utf-8");
    expect(anchorClick).toHaveBeenCalledOnce();
    expect(revokeObjectURL).not.toHaveBeenCalled();
    vi.advanceTimersByTime(999);
    expect(revokeObjectURL).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(revokeObjectURL).toHaveBeenCalledWith("blob:synthetic-test");
  });
});

describe("backend investigation pipeline", () => {
  it("starts an orchestrated investigation with the existing uploaded documents", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(orchestratedInvestigation));
    vi.stubGlobal("fetch", fetchMock);
    const letter = new File(["letter"], "letter.pdf", { type: "application/pdf" });
    const policy = new File(["policy"], "policy.pdf", { type: "application/pdf" });
    const stages = [];

    const result = await startOrchestratedInvestigation(letter, policy, (stage) => stages.push(stage));

    expect(new URL(fetchMock.mock.calls[0][0]).pathname).toBe("/orchestrator/investigate");
    expect(fetchMock.mock.calls[0][1].body.get("letter_file")).toBe(letter);
    expect(fetchMock.mock.calls[0][1].body.get("policy_file")).toBe(policy);
    expect(result.investigationId).toBe(orchestratedInvestigation.investigation_id);
    expect(result.evidencePack).toEqual(evidencePack);
    expect(stages).toHaveLength(1);
  });

  it("resumes with updated documents and generates an appeal only on explicit request", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse(orchestratedInvestigation))
      .mockResolvedValueOnce(jsonResponse(orchestratedInvestigation));
    vi.stubGlobal("fetch", fetchMock);
    const policy = new File(["updated policy"], "updated-policy.pdf", { type: "application/pdf" });

    await resumeOrchestratedInvestigation("investigation-184", { policyFile: policy });
    await generateOrchestratedAppeal("investigation-184");

    expect(new URL(fetchMock.mock.calls[0][0]).pathname).toBe(
      "/orchestrator/investigations/investigation-184/resume",
    );
    expect(fetchMock.mock.calls[0][1].body.get("policy_file")).toBe(policy);
    expect(new URL(fetchMock.mock.calls[1][0]).pathname).toBe(
      "/orchestrator/investigations/investigation-184/generate-appeal",
    );
  });

  it("uploads both documents and uses the real module endpoint sequence", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse(letterResult))
      .mockResolvedValueOnce(jsonResponse(policyResult))
      .mockResolvedValueOnce(jsonResponse(evidencePack))
      .mockResolvedValueOnce(jsonResponse(analysis));
    vi.stubGlobal("fetch", fetchMock);
    const letter = new File(["letter"], "letter.pdf", { type: "application/pdf" });
    const policy = new File(["policy"], "policy.pdf", { type: "application/pdf" });
    const stages = [];

    const result = await runInvestigation(letter, policy, (stage) => stages.push(stage));

    expect(fetchMock.mock.calls.map(([url]) => new URL(url).pathname)).toEqual([
      "/reader/letter",
      "/reader/policy",
      "/retriever/evidence",
      "/analyzer/analyze",
    ]);
    expect(fetchMock.mock.calls[0][1].body.get("file")).toBe(letter);
    expect(fetchMock.mock.calls[1][1].body.get("file")).toBe(policy);
    expect(JSON.parse(fetchMock.mock.calls[2][1].body)).toEqual({
      letter: letterResult,
      policy: policyResult,
      keyword_only: false,
    });
    expect(JSON.parse(fetchMock.mock.calls[3][1].body)).toEqual({ evidence_pack: evidencePack });
    expect(result).toEqual({ letter: letterResult, policy: policyResult, evidencePack, analysis });
    expect(stages).toHaveLength(4);
  });

  it("reports connection failures without substituting mock results", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("network error")));

    await expect(runInvestigation(
      new File(["letter"], "letter.pdf"),
      new File(["policy"], "policy.pdf"),
    )).rejects.toMatchObject({
      name: "ApiError",
      stage: "Rejection letter reading",
      message: expect.stringContaining("Could not connect"),
    });
  });

  it.each([
    [2, "Policy document reading"],
    [3, "Evidence retrieval"],
    [4, "AI assessment"],
  ])("reports a failed backend stage %s explicitly", async (failedCall, expectedStage) => {
    const responses = [
      jsonResponse(letterResult),
      jsonResponse(policyResult),
      jsonResponse(evidencePack),
      jsonResponse(analysis),
    ];
    responses[failedCall - 1] = jsonResponse({ error: "Synthetic stage failure" }, 503);
    vi.stubGlobal("fetch", vi.fn().mockImplementation(() => Promise.resolve(responses.shift())));

    await expect(runInvestigation(
      new File(["letter"], "letter.pdf"),
      new File(["policy"], "policy.pdf"),
    )).rejects.toMatchObject({
      stage: expectedStage,
      message: expect.stringContaining("Synthetic stage failure"),
    });
  });

  it("generates appeal only on request and surfaces Module 5 errors", async () => {
    const investigation = { letter: letterResult, policy: policyResult, evidencePack, analysis };
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ error: "Synthetic appeal failure" }, 502));
    vi.stubGlobal("fetch", fetchMock);

    await expect(generateAppeal(investigation)).rejects.toMatchObject({
      stage: "Appeal draft generation",
      message: expect.stringContaining("Synthetic appeal failure"),
    });
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({
      evidence_pack: evidencePack,
      analysis,
      letter: letterResult,
      policy: policyResult,
    });
  });
});
