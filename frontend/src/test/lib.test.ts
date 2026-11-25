import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../lib/api";
import { splitAnswerNotes } from "../lib/answerNotes";
import { callLog } from "../lib/callLog";
import { normalizeMath } from "../lib/latex";
import { hintFor } from "../components/ui";
import { mockFetch } from "./helpers";

afterEach(() => { vi.unstubAllGlobals(); callLog.clear(); });

describe("api client", () => {
  it("sends JSON with UTF-8 and keeps French accents intact", async () => {
    const { calls } = mockFetch([{ method: "POST", match: /\/conversations$/, body: { conversation_id: "c1", course_id: "math" } }]);
    await api.createConversation("math");
    expect(calls[0].url).toBe("/api/conversations");
    expect(calls[0].body).toEqual({ course_id: "math" });
    mockFetch([{ method: "POST", match: /messages$/, body: { conversation_id: "c1", answer: "Dérivée seconde : f″", sources: [], insufficient_context: false, personalization: null } }]);
    const reply = await api.sendMessage("c1", "math", "Qu'est-ce que la dérivée ?");
    expect(reply.answer).toBe("Dérivée seconde : f″");
  });

  it("includes student_id only when provided and puts query parameters in the URL", async () => {
    const { calls } = mockFetch([
      { method: "POST", match: /messages$/, body: { conversation_id: "c", answer: "", sources: [], insufficient_context: true, personalization: null } },
      { method: "GET", match: /profile/, body: {} },
    ]);
    await api.sendMessage("c", "math", "q");
    await api.sendMessage("c", "math", "q", "s1");
    await api.profile("s 1", "math");
    expect(calls[0].body).toEqual({ course_id: "math", message: "q" });
    expect(calls[1].body).toEqual({ course_id: "math", message: "q", student_id: "s1" });
    expect(calls[2].url).toBe("/api/students/s%201/profile?course_id=math");
  });

  it("turns FastAPI error details into readable messages", async () => {
    mockFetch([{ method: "POST", match: /quizzes\/generate/, status: 422, body: { detail: "Generated math quiz failed validation: option 2 duplicates option 1" } }]);
    const error = await api.generateQuiz({ student_id: "s", course_id: "math", question_count: 1, question_types: ["mcq"] }).catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(422);
    expect(error.message).toContain("failed validation");
    mockFetch([{ method: "POST", match: /conversations$/, status: 422, body: { detail: [{ loc: ["body", "course_id"], msg: "String should have at least 1 character" }] } }]);
    const validation = await api.createConversation("").catch((e) => e);
    expect(validation.message).toBe("course_id: String should have at least 1 character");
  });

  it("reports an unreachable backend and a timeout distinctly", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
    const network = await api.openApi().catch((e) => e);
    expect(network.kind).toBe("network");
    expect(network.message).toContain("python -m edumind.api");
    vi.useFakeTimers();
    vi.stubGlobal("fetch", vi.fn((_u: string, init?: RequestInit) => new Promise((_res, rej) => {
      init?.signal?.addEventListener("abort", () => rej(new DOMException("aborted", "AbortError")));
    })));
    const pending = api.history("c").catch((e) => e);
    await vi.advanceTimersByTimeAsync(31_000);
    const timeout = await pending;
    vi.useRealTimers();
    expect(timeout.kind).toBe("timeout");
  });

  it("records every call, with timing, in the developer log", async () => {
    mockFetch([{ method: "GET", match: /openapi/, body: { info: { title: "EduMind" }, paths: {} } }]);
    await api.openApi();
    const [entry] = callLog.snapshot();
    expect(entry).toMatchObject({ method: "GET", path: "/openapi.json", status: 200 });
    expect(typeof entry.ms).toBe("number");
  });

  it("handles a 204 delete", async () => {
    mockFetch([{ method: "DELETE", match: /conversations\/c1$/, status: 204 }]);
    await expect(api.deleteConversation("c1")).resolves.toBeNull();
  });
});

describe("answer notes", () => {
  it("splits trailing 'Note:' lines from the answer", () => {
    const result = splitAnswerNotes("La dérivée est $f'$.\n\nNote: page 12 is flagged as uncertain.\nNote: the formula was not found in the retrieved text.");
    expect(result.body).toBe("La dérivée est $f'$.");
    expect(result.notes).toEqual(["Note: page 12 is flagged as uncertain.", "Note: the formula was not found in the retrieved text."]);
  });
  it("leaves answers without notes untouched, and does not strip a Note mid-text", () => {
    expect(splitAnswerNotes("Bonjour").notes).toEqual([]);
    const middle = splitAnswerNotes("Note: first\nthen more text");
    expect(middle.notes).toEqual([]);
    expect(middle.body).toContain("then more text");
  });
});

describe("latex normalization", () => {
  it("converts \\( \\) and \\[ \\] but not code", () => {
    expect(normalizeMath("a \\(x^2\\) b")).toBe("a $x^2$ b");
    expect(normalizeMath("\\[\\frac{a}{b}\\]")).toContain("$$\n\\frac{a}{b}\n$$");
    expect(normalizeMath("a $$x+1$$ b")).toContain("\n$$\nx+1\n$$\n");
    expect(normalizeMath("`\\(x\\)`")).toBe("`\\(x\\)`");
    expect(normalizeMath("```\n\\[x\\]\n```")).toBe("```\n\\[x\\]\n```");
  });
});

describe("hintFor (provider-neutral LLM error hints)", () => {
  it("tells a daily quota from a per-minute rate limit", () => {
    expect(hintFor("Groq daily quota exhausted for this model (HTTP 429).")).toMatch(/daily quota/);
    expect(hintFor("Groq rate limit reached (HTTP 429). Wait a moment and retry.")).toMatch(/rate-limiting/);
  });
  it("explains key, model and network failures and ignores other errors", () => {
    expect(hintFor("Groq rejected the API key (HTTP 401). Check GROQ_API_KEY.")).toMatch(/GROQ_API_KEY/);
    expect(hintFor("GROQ_API_KEY is not set. Set it in your environment")).toMatch(/API key/);
    expect(hintFor("Groq model 'x' is unavailable (HTTP 404). Check LLM_MODEL.")).toMatch(/LLM_MODEL/);
    expect(hintFor("Could not reach Groq (network error).")).toMatch(/could not be reached/);
    expect(hintFor("Something unrelated")).toBeNull();
  });
});
