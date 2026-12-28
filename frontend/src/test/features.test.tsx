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
const reply = (answer: string) => ({
  body: { conversation_id: "c1", answer, sources: [], insufficient_context: false, personalization: null },
});

describe("choosing a course in the tutor", () => {
  it("lists the courses, suggests questions about the selected one and starts a new conversation on a change", async () => {
    const user = userEvent.setup();
    const { calls } = mockFetch([
      { method: "GET", match: /\/courses$/, body: { courses: [{ course_id: "math" }, { course_id: "physique" }] } },
      { method: "GET", match: /\/courses\/math\/suggestions$/, body: { course_id: "math", questions: ["Qu'est-ce qu'une limite ?"] } },
      { method: "GET", match: /\/courses\/physique\/suggestions$/, body: { course_id: "physique", questions: ["Comment se charge un condensateur ?"] } },
      { method: "POST", match: /\/conversations$/, handler: () => ({ body: { conversation_id: `c${calls.length}`, course_id: (calls.at(-1)!.body as { course_id: string }).course_id } }) },
      { method: "POST", match: /messages$/, ...reply("Réponse.") },
    ]);
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "Qu'est-ce qu'une limite ?" }));
    await screen.findByText("Réponse.");
    await user.selectOptions(screen.getByRole("combobox", { name: "Course" }), "physique");
    expect(screen.queryByText("Réponse.")).toBeNull();
    expect(screen.queryByText("Qu'est-ce qu'une limite ?")).toBeNull();
    await user.click(await screen.findByRole("button", { name: "Comment se charge un condensateur ?" }));
    await screen.findByText("Réponse.");
    const sent = calls.filter((c) => c.method === "POST").map((c) => (c.body as { course_id: string }).course_id);
    expect(sent).toEqual(["math", "math", "physique", "physique"]);
    expect(calls.every((c) => !(c.body as { help_level?: number } | undefined)?.help_level)).toBe(true);
    expect(screen.queryByText(/hint/i)).toBeNull();
  });

  it("falls back to questions that fit any course", async () => {
    mockFetch([]);
    render(<App />);
    expect(await screen.findByRole("button", { name: /notions les plus importantes/ })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

describe("sources of an answer", () => {
  it("shows the three most relevant passages first, and the rest on request", async () => {
    const user = userEvent.setup();
    const sources = [44, 43, 47, 51, 60].map((page_number) => ({ filename: FILE, page_number, relevant_excerpt: "x" }));
    mockFetch([created, { method: "POST", match: /messages$/, body: { ...reply("Réponse.").body, sources } }]);
    render(<App />);
    await user.type(screen.getByLabelText("Your question"), "Question{Enter}");
    await screen.findByText("Réponse.");
    expect(screen.getAllByRole("button", { name: /^Open page/ })).toHaveLength(3);
    await user.click(screen.getByRole("button", { name: "Show 2 more passages" }));
    expect(screen.getAllByRole("button", { name: /^Open page/ })).toHaveLength(5);
  });
});

describe("quiz hints", () => {
  const quiz = (extra = {}) => ({
    id: "q1", title: "Quiz", course_id: "math", topic: null, difficulty: "easy", status: "pending",
    questions: [{ id: "a", question_text: "Énoncé", question_type: "mcq", topic: "t", difficulty: "easy", options: ["Un", "Deux"], source_filename: FILE, source_page: 44, ...extra }],
  });
  const routes = [
    { method: "GET", match: /\/quizzes\?/, body: [{ id: "q1", title: "Quiz", course_id: "math", status: "pending", created_at: "2026-12-28T10:00:00" }] },
  ];

  it("gives two hints on request, then no more", async () => {
    const user = userEvent.setup();
    const replies = [{ status: 502, body: { detail: "HTTP 429" } }, { body: { question_id: "a", hints: ["Indice un"], remaining: 1 } },
      { body: { question_id: "a", hints: ["Indice un", "Indice deux"], remaining: 0 } }];
    const { calls } = mockFetch([...routes, { method: "GET", match: /\/quizzes\/q1\?/, body: quiz() },
      { method: "POST", match: /\/quizzes\/q1\/questions\/a\/hint$/, handler: () => replies.shift()! }]);
    render(<App />);
    await user.click(screen.getByRole("button", { name: "Quiz Center" }));
    await user.click(await screen.findByRole("button", { name: /not finished/ }));
    await user.click(await screen.findByRole("button", { name: "Give me a hint" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("HTTP 429");
    await user.click(screen.getByRole("button", { name: "Give me a hint" }));
    expect(await screen.findByText("Indice un")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Another hint" }));
    expect(await screen.findByText("Indice deux")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /hint/i })).toBeNull();
    expect(calls.at(-1)?.body).toEqual({ student_id: "student-1" });
  });

  it("shows the hints already used when the quiz is reopened", async () => {
    const user = userEvent.setup();
    mockFetch([...routes, { method: "GET", match: /\/quizzes\/q1\?/, body: quiz({ hints: ["Indice un"] }) }]);
    render(<App />);
    await user.click(screen.getByRole("button", { name: "Quiz Center" }));
    await user.click(await screen.findByRole("button", { name: /not finished/ }));
    expect(await screen.findByText("Indice un")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Another hint" })).toBeInTheDocument();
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
      if (!url.includes("/pages/")) return Response.json({ detail: "none" }, { status: 404 });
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
