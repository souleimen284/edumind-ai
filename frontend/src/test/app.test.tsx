import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { callLog } from "../lib/callLog";
import { mockFetch } from "./helpers";

beforeEach(() => { window.history.replaceState(null, "", "/"); });
afterEach(() => { vi.unstubAllGlobals(); callLog.clear(); });

const tutorReply = {
  conversation_id: "c1",
  answer: "La dérivée seconde est $f''(x)$.\n\nNote: page 44 is marked as uncertain in the extraction.",
  sources: [{ filename: "math_bac technique_book.pdf", page_number: 44, relevant_excerpt: "Dérivée seconde : Soit f une fonction dérivable" }],
  insufficient_context: false,
  personalization: null,
};

describe("AI Tutor", () => {
  it("creates a conversation, shows the answer, math, notes and sources, without duplicates", async () => {
    const user = userEvent.setup();
    const { calls } = mockFetch([
      { method: "POST", match: /\/conversations$/, body: { conversation_id: "c1", course_id: "math" } },
      { method: "POST", match: /\/conversations\/c1\/messages$/, body: tutorReply },
    ]);
    const { container } = render(<App />);
    await user.type(screen.getByLabelText("Your question"), "Qu'est-ce que la dérivée seconde ?");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("Generated explanation")).toBeInTheDocument();
    expect(container.querySelectorAll(".katex").length).toBeGreaterThan(0);
    expect(screen.getByText("Check the formulas in the book")).toBeInTheDocument();
    expect(screen.getByText(/page 44 is marked as uncertain/)).toBeInTheDocument();
    expect(screen.getByText("Page 44")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Page 44/ }));
    expect(screen.getByText(/Soit f une fonction dérivable/)).toBeInTheDocument();
    expect(screen.getAllByText("Qu'est-ce que la dérivée seconde ?")).toHaveLength(1);
    const sent = calls.filter((c) => c.method === "POST");
    expect(sent.map((c) => c.url)).toEqual(["/api/conversations", "/api/conversations/c1/messages"]);
    expect(sent[1].body).toMatchObject({ course_id: "math", message: "Qu'est-ce que la dérivée seconde ?", student_id: "student-1" });
  });

  it("supports follow-up questions in the same conversation (one conversation created)", async () => {
    const user = userEvent.setup();
    const { calls } = mockFetch([
      { method: "POST", match: /\/conversations$/, body: { conversation_id: "c1", course_id: "math" } },
      { method: "POST", match: /messages$/, body: { ...tutorReply, answer: "Réponse." } },
    ]);
    render(<App />);
    for (const question of ["Première ?", "Suite ?"]) {
      await user.type(screen.getByLabelText("Your question"), question);
      await user.click(screen.getByRole("button", { name: "Send" }));
      await waitFor(() => expect(screen.getAllByText("Generated explanation").length).toBeGreaterThan(0));
    }
    await waitFor(() => expect(screen.getAllByText("Generated explanation")).toHaveLength(2));
    expect(calls.filter((c) => c.url.endsWith("/conversations"))).toHaveLength(1);
    expect(calls.filter((c) => c.url.endsWith("/messages"))).toHaveLength(2);
  });

  it("shows the insufficient-context state distinctly", async () => {
    const user = userEvent.setup();
    mockFetch([
      { method: "POST", match: /\/conversations$/, body: { conversation_id: "c1", course_id: "math" } },
      { method: "POST", match: /messages$/, body: { ...tutorReply, answer: "Je ne trouve pas.", sources: [], insufficient_context: true } },
    ]);
    render(<App />);
    await user.type(screen.getByLabelText("Your question"), "Produit ?");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("Insufficient course context")).toBeInTheDocument();
    expect(screen.getByText("No sources were retrieved for this answer.")).toBeInTheDocument();
  });

  it("shows an error with Retry, and retrying does not duplicate the question", async () => {
    const user = userEvent.setup();
    let attempts = 0;
    mockFetch([
      { method: "POST", match: /\/conversations$/, body: { conversation_id: "c1", course_id: "math" } },
      { method: "POST", match: /messages$/, handler: () => (++attempts === 1 ? { status: 500, body: { detail: "LLM unavailable" } } : { body: { ...tutorReply, answer: "Réussi." } }) },
    ]);
    render(<App />);
    await user.type(screen.getByLabelText("Your question"), "Question fragile");
    await user.click(screen.getByRole("button", { name: "Send" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("LLM unavailable");
    await user.click(within(alert).getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Réussi.")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getAllByText("Question fragile")).toHaveLength(1);
    expect(attempts).toBe(2);
  });

  it("shows a model quota failure as an error with a hint, not as insufficient context", async () => {
    const user = userEvent.setup();
    mockFetch([
      { method: "POST", match: /\/conversations$/, body: { conversation_id: "c1", course_id: "math" } },
      { method: "POST", match: /messages$/, status: 502, body: { detail: "Groq daily quota exhausted for this model (HTTP 429). Try again after it resets, or switch model/provider." } },
    ]);
    render(<App />);
    await user.type(screen.getByLabelText("Your question"), "Dérivée seconde ?");
    await user.click(screen.getByRole("button", { name: "Send" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("HTTP 429");
    expect(alert).toHaveTextContent("daily quota is used up");
    expect(within(alert).getByRole("button", { name: "Retry" })).toBeInTheDocument();
    expect(screen.queryByText("Insufficient course context")).toBeNull();
  });

  it("reports an unreachable backend when the conversation cannot be created, and can retry", async () => {
    const user = userEvent.setup();
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
    render(<App />);
    await user.type(screen.getByLabelText("Your question"), "Bonjour");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Cannot reach the backend");
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });
});

describe("History", () => {
  it("lists conversations from this browser, loads messages from the backend and deletes with confirmation", async () => {
    const user = userEvent.setup();
    localStorage.setItem("edumind.conversations.v1", JSON.stringify([
      { id: "c9", courseId: "math", title: "Ancienne question", createdAt: "2026-11-25T10:00:00Z", updatedAt: "2026-11-25T10:00:00Z" },
    ]));
    const { calls } = mockFetch([
      { method: "GET", match: /\/conversations\/c9\/history$/, body: { conversation_id: "c9", messages: [{ role: "human", content: "Ancienne question" }, { role: "ai", content: "Ancienne réponse $x^2$" }] } },
      { method: "DELETE", match: /\/conversations\/c9$/, status: 204 },
    ]);
    render(<App />);
    await user.click(screen.getByRole("button", { name: "History" }));
    await user.click(screen.getByRole("button", { name: /Open conversation: Ancienne question/ }));
    expect(await screen.findByText(/Ancienne réponse/)).toBeInTheDocument();
    expect(screen.getByText(/keeps the text only, not the retrieved sources/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "History" }));
    await user.click(screen.getByRole("button", { name: /Delete conversation/ }));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false); // not before confirmation
    await user.click(screen.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE" && c.url.endsWith("/conversations/c9"))).toBe(true));
    expect(await screen.findByText("No conversations from this browser yet")).toBeInTheDocument();
  });
});

describe("Quiz Center", () => {
  const quiz = {
    id: "q1", title: "Dérivée seconde", course_id: "math", topic: "dérivée seconde", difficulty: "medium", status: "pending",
    adaptive_difficulty: false, difficulty_reason: "Requested by the student",
    math_validation: { checked_by_solver: true, verified_questions: 1, unverified_questions: 1 },
    questions: [
      { id: "a", question_text: "Pour quelle valeur $x_0$ ?", question_type: "mcq", topic: "t", difficulty: "medium", options: ["$x_0 = -1$", "$x_0 = 1$"], source_filename: "b.pdf", source_page: 43 },
      { id: "b", question_text: "Que signifie un point d'inflexion ?", question_type: "short_answer", topic: "t", difficulty: "medium", options: [], source_filename: "b.pdf", source_page: 44 },
    ],
  };

  it("generates, answers, submits to the backend grader and shows feedback", async () => {
    const user = userEvent.setup();
    const { calls } = mockFetch([
      { method: "GET", match: /\/quizzes\?student_id/, body: [] },
      { method: "POST", match: /quizzes\/generate$/, body: quiz },
      { method: "POST", match: /quizzes\/q1\/submit$/, body: {
        quiz_id: "q1", total_score: 10, max_score: 20, percentage: 50, correct_answers: 1, incorrect_answers: 1,
        evaluations: [
          { question_id: "a", score: 10, max_score: 10, is_correct: true, feedback: "Car $-6x-6=0$ donne $x_0=-1$.", missing_concepts: [] },
          { question_id: "b", score: 0, max_score: 10, is_correct: false, feedback: "Il faut parler de la tangente.", missing_concepts: ["tangente"] },
        ] } },
    ]);
    render(<App />);
    await user.click(screen.getByRole("button", { name: "Quiz Center" }));
    await user.click(screen.getByRole("button", { name: "Generate quiz" }));
    expect(await screen.findByText("Dérivée seconde")).toBeInTheDocument();
    expect(screen.getByTestId("math-validation")).toHaveTextContent("1 question(s) verified by an independent solver");
    expect(calls.find((c) => c.url.endsWith("/quizzes/generate"))?.body).toEqual({
      student_id: "student-1", course_id: "math", question_count: 3, question_types: ["mcq", "short_answer"],
    });
    const submit = screen.getByRole("button", { name: /Answer every question/ });
    expect(submit).toBeDisabled();
    await user.click(screen.getAllByRole("radio")[0]);
    await user.type(screen.getByLabelText("Answer to question 2"), "La courbe change de concavité");
    await user.click(screen.getByRole("button", { name: "Submit answers" }));
    expect(await screen.findByTestId("score")).toHaveTextContent("10 / 20");
    expect(screen.getByText("Il faut parler de la tangente.")).toBeInTheDocument();
    expect(screen.getByText(/Missing concepts: tangente/)).toBeInTheDocument();
    const submitCall = calls.find((c) => c.url.endsWith("/submit"));
    expect(submitCall?.body).toEqual({ student_id: "student-1", answers: { a: "$x_0 = -1$", b: "La courbe change de concavité" } });
  });

  it("shows a failed generation (HTTP 422) with its reason and a Retry button", async () => {
    const user = userEvent.setup();
    mockFetch([
      { method: "GET", match: /\/quizzes\?student_id/, body: [] },
      { method: "POST", match: /quizzes\/generate$/, status: 422, body: { detail: "Generated math quiz failed validation: question 1 cites page 99 which was not retrieved" } },
    ]);
    render(<App />);
    await user.click(screen.getByRole("button", { name: "Quiz Center" }));
    await user.click(screen.getByRole("button", { name: "Generate quiz" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("HTTP 422");
    expect(alert).toHaveTextContent("cites page 99");
    expect(within(alert).getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });
});

describe("Learning dashboard", () => {
  it("shows an honest empty state when there is no data", async () => {
    const user = userEvent.setup();
    mockFetch([
      { method: "GET", match: /profile/, body: { student_id: "student-1", course_id: null, totals: { quizzes_completed: 0, questions_answered: 0, correct_answers: 0, overall_percentage: 0 }, topics: [], attention_topics: [], quiz_history: [] } },
      { method: "GET", match: /recommendations/, body: [] },
    ]);
    render(<App />);
    await user.click(screen.getByRole("button", { name: "Learning" }));
    expect(await screen.findByText("No learning data yet")).toBeInTheDocument();
  });

  it("shows real mastery and recommendations, and starts the suggested quiz through the backend", async () => {
    const user = userEvent.setup();
    const request = { student_id: "student-1", course_id: "math", topic: "dérivées", question_count: 3, question_types: ["mcq", "true_false"] };
    const { calls } = mockFetch([
      { method: "GET", match: /profile/, body: {
        student_id: "student-1", course_id: null,
        totals: { quizzes_completed: 2, questions_answered: 6, correct_answers: 3, overall_percentage: 50 },
        topics: [{ course_id: "math", topic: "dérivées", mastery_score: 42.4, mastery_level: "needs_practice", confidence: "medium", status: "repeated_mistakes", flags: [], needs_attention: true, questions_answered: 6, quizzes_taken: 2, missed_concepts: [{ concept: "tangente", count: 2 }], history: [{ quiz_id: "x", completed_at: null, percentage: 33, questions: 3, wrong: 2 }, { quiz_id: "y", completed_at: null, percentage: 67, questions: 3, wrong: 1 }] }],
        attention_topics: [{ course_id: "math", topic: "dérivées" }],
        quiz_history: [{ quiz_id: "y", course_id: "math", title: "Quiz dérivées", completed_at: null, questions: 3, percentage: 67 }] } },
      { method: "GET", match: /recommendations/, body: [{ priority: "high", type: "review_concepts", course_id: "math", topic: "dérivées", recommendation: "Revoyez les dérivées.", reason: "Mastery 42%.", suggested_difficulty: "easy", actions: [{ type: "generate_quiz", endpoint: "POST /quizzes/generate", request }], sources: [{ filename: "b.pdf", page_number: 44 }] }] },
      { method: "POST", match: /quizzes\/generate$/, body: { id: "q9", title: "Quiz ciblé", course_id: "math", topic: "dérivées", difficulty: "easy", status: "pending", questions: [] } },
      { method: "GET", match: /\/quizzes\/q9\?student_id/, body: { id: "q9", title: "Quiz ciblé", course_id: "math", topic: "dérivées", difficulty: "easy", status: "pending", questions: [] } },
      { method: "GET", match: /\/quizzes\?student_id/, body: [] },
    ]);
    render(<App />);
    await user.click(screen.getByRole("button", { name: "Learning" }));
    expect(await screen.findByText("Mastery by topic")).toBeInTheDocument();
    expect(screen.getByText("42%")).toBeInTheDocument();
    expect(screen.getByText("tangente (2)")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /Quiz scores: 33, 67 percent/ })).toBeInTheDocument();
    expect(screen.getByText(/Course pages:/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "44" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Start the suggested quiz" }));
    expect(await screen.findByText("Quiz ciblé")).toBeInTheDocument();
    expect(calls.find((c) => c.url.endsWith("/quizzes/generate"))?.body).toEqual(request);
  });
});

describe("Developer panel", () => {
  it("checks the API through its published description and shows recorded calls with timing", async () => {
    const user = userEvent.setup();
    mockFetch([{ method: "GET", match: /openapi\.json$/, body: { info: { title: "EduMind AI Conversational Tutor", version: "0.1.0" }, paths: { "/conversations": {}, "/quizzes": {} } } }]);
    render(<App />);
    await user.click(screen.getByRole("button", { name: "Developer" }));
    expect(await screen.findByText("Reachable")).toBeInTheDocument();
    expect(screen.getByText(/EduMind AI Conversational Tutor v0.1.0/)).toBeInTheDocument();
    expect(screen.getAllByText(/GET \/openapi\.json/).length).toBeGreaterThan(0);
    expect(screen.getByText(/Nothing yet\. Ask the tutor a question\./)).toBeInTheDocument();
  });

  it("shows the active LLM provider and model, never a credential", async () => {
    const user = userEvent.setup();
    mockFetch([
      { method: "GET", match: /openapi\.json$/, body: { info: {}, paths: {} } },
      { method: "GET", match: /system\/llm$/, body: { provider: "groq", model: "openai/gpt-oss-120b" } },
    ]);
    render(<App />);
    await user.click(screen.getByRole("button", { name: "Developer" }));
    expect(await screen.findByText("openai/gpt-oss-120b")).toBeInTheDocument();
    expect(screen.getByText("groq")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/gsk_|API_KEY=/);
  });

  it("after a tutor exchange shows the insufficient flag, page numbers, parsed notes and the raw payload", async () => {
    const user = userEvent.setup();
    mockFetch([
      { method: "GET", match: /openapi\.json$/, body: { info: {}, paths: {} } },
      { method: "POST", match: /\/conversations$/, body: { conversation_id: "c1", course_id: "math" } },
      { method: "POST", match: /messages$/, body: tutorReply },
    ]);
    render(<App />);
    await user.type(screen.getByLabelText("Your question"), "Dérivée seconde ?");
    await user.click(screen.getByRole("button", { name: "Send" }));
    await screen.findByText("Generated explanation");
    await user.click(screen.getByRole("button", { name: "Developer" }));
    expect(await screen.findByText("insufficient_context: false")).toBeInTheDocument();
    expect(screen.getByText("pages: 44")).toBeInTheDocument();
    expect(screen.getByText("Answer-check notes parsed from the answer text")).toBeInTheDocument();
    expect(screen.getByText(/not part of the API response/)).toBeInTheDocument();
    expect(screen.getAllByText(/"conversation_id": "c1"/).length).toBeGreaterThan(0);
    expect(screen.getByText("c1")).toBeInTheDocument();
  });

  it("reports an unreachable backend", async () => {
    const user = userEvent.setup();
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
    render(<App />);
    await user.click(screen.getByRole("button", { name: "Developer" }));
    expect(await screen.findByText("Unreachable")).toBeInTheDocument();
  });
});

describe("Courses page", () => {
  const pdf = () => new File(["%PDF-1.4"], "livre.pdf", { type: "application/pdf" });
  const job = (over: Record<string, unknown> = {}) => ({
    id: "j1", course_id: "physique", filename: "livre.pdf", profile: "default", status: "running",
    message: "Indexing 12 passages", pages: 3, text_pages: 3, chunks_added: 0, ...over,
  });

  async function openCourses(user: ReturnType<typeof userEvent.setup>) {
    await user.click(screen.getByRole("button", { name: "Courses" }));
  }

  it("lists indexed courses and offers an empty state", async () => {
    const user = userEvent.setup();
    mockFetch([{ method: "GET", match: /\/courses$/, body: { courses: [{ course_id: "math", chunks: 120, files: ["book.pdf"], pages: 40 }] } }]);
    render(<App />);
    await openCourses(user);
    expect(await screen.findByText("book.pdf · 40 pages · 120 passages")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Use in tutor" })).toBeInTheDocument();
  });

  it("validates the course id and the file before allowing an upload", async () => {
    const user = userEvent.setup({ applyAccept: false });
    mockFetch([{ method: "GET", match: /\/courses$/, body: { courses: [] } }]);
    render(<App />);
    await openCourses(user);
    await screen.findByText("No course yet");
    const submit = screen.getByRole("button", { name: "Upload and index" });
    await user.type(screen.getByLabelText("Course id"), "bad id!");
    expect(screen.getByRole("alert")).toHaveTextContent("1–50 letters");
    await user.upload(screen.getByLabelText("PDF file"), new File(["x"], "notes.txt", { type: "text/plain" }));
    expect(screen.getAllByRole("alert").some((a) => /Choose a PDF/.test(a.textContent ?? ""))).toBe(true);
    expect(submit).toBeDisabled();
  });

  it("uploads the PDF, follows the indexing job and offers to open the course", async () => {
    const user = userEvent.setup();
    let polls = 0;
    const { calls } = mockFetch([
      { method: "GET", match: /\/courses$/, body: { courses: [] } },
      { method: "POST", match: /\/courses\?/, status: 202, body: job() },
      { method: "GET", match: /courses\/jobs\/j1$/, handler: () => ({ body: ++polls < 2 ? job() : job({ status: "done", message: "Indexed 12 new passages.", chunks_added: 12 }) }) },
    ]);
    render(<App />);
    await openCourses(user);
    await screen.findByText("No course yet");
    await user.type(screen.getByLabelText("Course id"), "physique");
    await user.upload(screen.getByLabelText("PDF file"), pdf());
    await user.click(screen.getByRole("button", { name: "Upload and index" }));
    const post = calls.find((c) => c.method === "POST")!;
    expect(post.url).toMatch(/course_id=physique/);
    expect(post.url).toMatch(/filename=livre\.pdf/);
    expect(post.url).toMatch(/chunking_profile=default/);
    expect(post.url).not.toMatch(/append/);
    expect(await screen.findByText(/Indexed 12 new passages/, undefined, { timeout: 6000 })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open in AI Tutor" })).toBeInTheDocument();
  }, 10000);

  it("asks for confirmation before adding to an existing course and sends append", async () => {
    const user = userEvent.setup();
    const { calls } = mockFetch([
      { method: "GET", match: /\/courses$/, body: { courses: [{ course_id: "math", chunks: 5, files: ["b.pdf"], pages: 2 }] } },
      { method: "POST", match: /\/courses\?/, status: 202, body: job({ course_id: "math" }) },
      { method: "GET", match: /courses\/jobs\/j1$/, body: job({ course_id: "math", status: "done", message: "Indexed 3 new passages." }) },
    ]);
    render(<App />);
    await openCourses(user);
    await screen.findByText("b.pdf · 2 pages · 5 passages");
    await user.type(screen.getByLabelText("Course id"), "math");
    await user.upload(screen.getByLabelText("PDF file"), pdf());
    const submit = screen.getByRole("button", { name: "Upload and index" });
    expect(submit).toBeDisabled();
    await user.click(screen.getByRole("checkbox"));
    expect(submit).toBeEnabled();
    await user.click(submit);
    expect(calls.find((c) => c.method === "POST")!.url).toMatch(/append=true/);
  });

  it("shows a failed indexing job and a rejected upload as errors", async () => {
    const user = userEvent.setup();
    mockFetch([
      { method: "GET", match: /\/courses$/, body: { courses: [] } },
      { method: "POST", match: /\/courses\?/, status: 409, body: { detail: "Course 'x' already exists." } },
    ]);
    render(<App />);
    await openCourses(user);
    await screen.findByText("No course yet");
    await user.type(screen.getByLabelText("Course id"), "x");
    await user.upload(screen.getByLabelText("PDF file"), pdf());
    await user.click(screen.getByRole("button", { name: "Upload and index" }));
    expect(await screen.findByText(/already exists/)).toBeInTheDocument();
  });

  it("reports a job that failed during indexing", async () => {
    const user = userEvent.setup();
    mockFetch([
      { method: "GET", match: /\/courses$/, body: { courses: [] } },
      { method: "POST", match: /\/courses\?/, status: 202, body: job() },
      { method: "GET", match: /courses\/jobs\/j1$/, body: job({ status: "failed", message: "ValueError: No selectable text found in this PDF" }) },
    ]);
    render(<App />);
    await openCourses(user);
    await screen.findByText("No course yet");
    await user.type(screen.getByLabelText("Course id"), "scan");
    await user.upload(screen.getByLabelText("PDF file"), pdf());
    await user.click(screen.getByRole("button", { name: "Upload and index" }));
    expect(await screen.findByText(/No selectable text found/, undefined, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.getByText("Indexing failed")).toBeInTheDocument();
  });
});
