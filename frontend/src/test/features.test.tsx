import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { callLog } from "../lib/callLog";
import { mockFetch } from "./helpers";

beforeEach(() => { window.history.replaceState(null, "", "/"); });
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); callLog.clear(); });

const FILE = "math_bac technique_book.pdf";
const created = { method: "POST", match: /\/conversations$/, body: { conversation_id: "c1", course_id: "math" } };
const reply = (answer: string, level?: number) => ({
  body: { conversation_id: "c1", answer, sources: [], insufficient_context: false, personalization: null, hint: level ? { level } : null },
});

describe("hint mode", () => {
  it("goes from a small hint to a bigger hint to the full solution of the same exercise", async () => {
    const user = userEvent.setup();
    const replies = [reply("Indice un", 1), reply("Indice deux", 2), reply("Solution", 3)];
    const { calls } = mockFetch([created, { method: "POST", match: /messages$/, handler: () => replies.shift()! }]);
    render(<App />);
    await user.click(screen.getByRole("checkbox", { name: /Hint mode/ }));
    await user.type(screen.getByLabelText("Your question"), "Exercice 1");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("Small hint")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Bigger hint" }));
    expect(await screen.findByText("Indice deux")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Show the full solution" })).toHaveLength(1); // only on the last answer
    await user.click(screen.getByRole("button", { name: "Show the full solution" }));
    expect(await screen.findByText("Full solution")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /hint|full solution/i })).toBeNull();
    expect(calls.slice(1).map((c) => (c.body as { help_level: number }).help_level)).toEqual([1, 2, 3]);
  });

  it("is off by default, and Retry after an error keeps the hint level", async () => {
    const user = userEvent.setup();
    const replies = [{ status: 502, body: { detail: "HTTP 429" } }, reply("Indice", 1), reply("Réponse")];
    const { calls } = mockFetch([created, { method: "POST", match: /messages$/, handler: () => replies.shift()! }]);
    render(<App />);
    const toggle = screen.getByRole("checkbox", { name: /Hint mode/ });
    expect(toggle).not.toBeChecked();
    await user.click(toggle);
    await user.type(screen.getByLabelText("Your question"), "Exercice{Enter}");
    await user.click(await screen.findByRole("button", { name: "Retry" }));
    await screen.findByText("Indice");
    await user.click(toggle);
    await user.type(screen.getByLabelText("Your question"), "Question{Enter}");
    await screen.findByText("Réponse");
    expect(calls.slice(1).map((c) => (c.body as { help_level?: number }).help_level)).toEqual([1, 1, undefined]);
  });
});

const mistake = (id: string, extra = {}) => ({
  question_id: id, quiz_id: "q", course_id: "math", quiz_title: "Quiz", topic: "dérivées", difficulty: "easy",
  question_text: `Énoncé ${id}`, question_type: "mcq", options: ["Choix A", "Choix B"], your_answer: "Choix A",
  correct_answer: "Choix B", explanation: "Parce que.", feedback: "", source_filename: FILE, source_page: 44,
  answered_at: "2026-12-20T10:00:00", tries: 0, fixed: false, ...extra,
});

describe("mistake notebook", () => {
  it("hides the answer until asked, and marks a mistake fixed without moving it", async () => {
    const user = userEvent.setup();
    let fixed = false;
    const { calls } = mockFetch([
      { method: "GET", match: /\/students\/student-1\/mistakes$/, handler: () => ({
        body: fixed ? { to_review: 1, fixed: 1, mistakes: [mistake("m2"), mistake("m1", { fixed: true, tries: 1 })] }
          : { to_review: 2, fixed: 0, mistakes: [mistake("m1"), mistake("m2")] } }) },
      { method: "POST", match: /mistakes\/m1\/retry$/, handler: () => { fixed = true; return { body: { question_id: "m1", fixed: true, score: 10, max_score: 10, feedback: "Bien vu" } }; } },
    ]);
    render(<App />);
    await user.click(screen.getByRole("button", { name: "Mistakes" }));
    expect(await screen.findByText("2 to review · 0 fixed")).toBeInTheDocument();
    expect(screen.queryByText("Choix B")).toBeNull();
    await user.click(screen.getAllByRole("button", { name: "Show explanation" })[0]);
    expect(screen.getByText("Choix B")).toBeInTheDocument();
    await user.click(screen.getAllByRole("button", { name: "Try again" })[0]);
    expect(screen.queryByText("Parce que.")).toBeNull(); // the explanation closes while answering
    expect(screen.getByRole("button", { name: "Check my answer" })).toBeDisabled();
    await user.click(screen.getByRole("radio", { name: "Choix B" }));
    await user.click(screen.getByRole("button", { name: "Check my answer" }));
    expect(await screen.findByText("Correct this time.")).toBeInTheDocument();
    expect(await screen.findByText("1 to review · 1 fixed")).toBeInTheDocument();
    expect(screen.getAllByText(/Énoncé/).map((e) => e.textContent)).toEqual(["Énoncé m1", "Énoncé m2"]);
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ answer: "Choix B" });
  });

  it("explains an empty notebook", async () => {
    const user = userEvent.setup();
    mockFetch([{ method: "GET", match: /mistakes$/, body: { to_review: 0, fixed: 0, mistakes: [] } }]);
    render(<App />);
    await user.click(screen.getByRole("button", { name: "Mistakes" }));
    expect(await screen.findByText("No mistakes yet")).toBeInTheDocument();
  });
});

describe("book page viewer", () => {
  async function openPage(respond: (url: string) => Response) {
    const user = userEvent.setup();
    URL.createObjectURL = vi.fn(() => "blob:page");
    URL.revokeObjectURL = vi.fn();
    const urls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/conversations")) return Response.json(created.body);
      if (url.endsWith("/messages")) return Response.json({ ...reply("Voir le livre.").body, sources: [{ filename: FILE, page_number: 44, relevant_excerpt: "x" }] });
      urls.push(url);
      return respond(url);
    }));
    render(<App />);
    await user.type(screen.getByLabelText("Your question"), "Question{Enter}");
    await user.click(await screen.findByRole("button", { name: "Open page 44 in the book" }));
    return { user, urls };
  }

  it("shows the cited page, turns pages and closes with Escape", async () => {
    const { user, urls } = await openPage(() => new Response("png", { headers: { "X-Page-Count": "45" } }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByRole("img", { name: `Page 44 of ${FILE}` })).toHaveAttribute("src", "blob:page");
    expect(urls[0]).toBe("/api/courses/math/pages/44?filename=math_bac+technique_book.pdf");
    await user.click(within(dialog).getByRole("button", { name: "Next page" }));
    expect(await within(dialog).findByText("Page 45 / 45")).toBeInTheDocument();
    await waitFor(() => expect(urls[1]).toContain("/pages/45?"));
    expect(within(dialog).getByRole("button", { name: "Next page" })).toBeDisabled();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(URL.revokeObjectURL).toHaveBeenCalled();
  });

  it("explains when the PDF is not stored", async () => {
    await openPage(() => Response.json({ detail: "The PDF of this course is not stored on the server." }, { status: 404 }));
    expect(await screen.findByRole("alert")).toHaveTextContent("not stored on the server");
  });
});
