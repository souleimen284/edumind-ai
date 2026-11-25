/**
 * Live integration test: the frontend's real API client against a running backend, through the
 * Vite proxy (/api). Skipped unless EDUMIND_E2E_URL is set, e.g. EDUMIND_E2E_URL=http://127.0.0.1:4173/api
 * Against tests/e2e_stub_backend.py this proves the plumbing (contracts, UTF-8, grading, proxy);
 * it says nothing about answer quality.
 */
import { render } from "@testing-library/react";
import { beforeAll, describe, expect, it, vi } from "vitest";
import { Markdown } from "../components/Markdown";
import { api, ApiError } from "../lib/api";
import { splitAnswerNotes } from "../lib/answerNotes";

const url = process.env.EDUMIND_E2E_URL;

describe.skipIf(!url)("live backend", () => {
  beforeAll(() => { vi.stubEnv("VITE_API_BASE_URL", url!); });

  it("publishes its API description and the routes the frontend uses", async () => {
    const doc = await api.openApi();
    expect(doc.info?.title).toBe("EduMind AI Conversational Tutor");
    for (const path of ["/conversations", "/quizzes/generate", "/quizzes/{quiz_id}/submit", "/students/{student_id}/profile", "/students/{student_id}/recommendations"]) {
      expect(Object.keys(doc.paths ?? {})).toContain(path);
    }
  });

  it("tutor: math conversation with sources, notes, UTF-8, KaTeX, history and follow-up", async () => {
    const { conversation_id: id } = await api.createConversation("math");
    const reply = await api.sendMessage(id, "math", "Qu'est-ce que la dérivée seconde ?", "e2e-student");
    expect(reply.conversation_id).toBe(id);
    expect(reply.answer).toContain("dérivée seconde");           // accents survive proxy + JSON
    expect(reply.sources.map((s) => s.page_number)).toEqual([44, 43, 47]);
    expect(reply.sources[0]).toMatchObject({ filename: "math_bac technique_book.pdf" });
    expect(reply.insufficient_context).toBe(false);
    const { body, notes } = splitAnswerNotes(reply.answer);
    expect(notes.length).toBeGreaterThan(0);                      // backend appended honest check notes
    expect(notes.join(" ")).toMatch(/99/);                         // page 99 was cited but never retrieved
    const { container } = render(<Markdown>{body}</Markdown>);
    expect(container.querySelectorAll(".katex").length).toBeGreaterThan(0);
    expect(container.querySelector(".katex-error")).toBeNull();
    expect(container.querySelector(".katex-display")).not.toBeNull();
    const follow = await api.sendMessage(id, "math", "Et un exemple ?", "e2e-student");
    expect(follow.answer.length).toBeGreaterThan(0);
    const history = await api.history(id);
    expect(history.messages.map((m) => m.role)).toEqual(["human", "ai", "human", "ai"]);
    expect(history.messages[0].content).toBe("Qu'est-ce que la dérivée seconde ?");
  });

  it("tutor: non-math course and insufficient context", async () => {
    const history = await api.createConversation("history");
    const ok = await api.sendMessage(history.conversation_id, "history", "Quand a commencé la Révolution ?");
    expect(ok.sources[0].page_number).toBe(3);
    expect(ok.insufficient_context).toBe(false);
    const empty = await api.createConversation("empty");
    const none = await api.sendMessage(empty.conversation_id, "empty", "Question sans contexte");
    expect(none.insufficient_context).toBe(true);
    expect(none.sources).toEqual([]);
  });

  it("deleting a conversation removes its history", async () => {
    const { conversation_id: id } = await api.createConversation("history");
    await api.sendMessage(id, "history", "Bonjour le cours");
    await expect(api.deleteConversation(id)).resolves.toBeNull();
    expect((await api.history(id)).messages).toEqual([]);
  });

  it("quiz: generate, grade correct answers, grade wrong answers, results, list, profile, recommendations", async () => {
    const student = `e2e-${Date.now()}`;
    const request = { student_id: student, course_id: "math", topic: "dérivée seconde", question_count: 2, question_types: ["mcq" as const, "short_answer" as const] };
    const good = await api.generateQuiz(request);
    expect(good.questions.map((q) => q.question_type)).toEqual(["mcq", "short_answer"]);
    // The stub solver answers both questions, so both count as verified (real Gemini leaves free text unverified).
    expect(good.math_validation).toEqual({ checked_by_solver: true, verified_questions: 2, unverified_questions: 0 });
    expect(good.questions[0]).not.toHaveProperty("correct_option");   // answers are never exposed before grading
    const [mcq, short] = good.questions;
    const graded = await api.submitQuiz(good.id, student, { [mcq.id]: "$x_0 = -1$", [short.id]: "La courbe traverse sa tangente au point d'inflexion" });
    expect(graded).toMatchObject({ total_score: 20, max_score: 20, percentage: 100, correct_answers: 2 });

    const bad = await api.generateQuiz(request);
    const wrong = await api.submitQuiz(bad.id, student, { [bad.questions[0].id]: "$x_0 = 0$", [bad.questions[1].id]: "Je ne sais pas" });
    expect(wrong.correct_answers).toBe(0);
    expect(wrong.evaluations[0].feedback).toContain("Correct option");
    expect(wrong.evaluations[1].missing_concepts).toContain("tangente");
    await expect(api.submitQuiz(bad.id, student, { x: "y" })).rejects.toMatchObject({ status: 422 }); // already submitted

    const stored = await api.quizResults(good.id, student);
    expect(stored.total_score).toBe(20);
    expect((await api.getQuiz(good.id, student)).status).toBe("completed");
    expect((await api.listQuizzes(student)).map((q) => q.id).sort()).toEqual([good.id, bad.id].sort());
    await expect(api.getQuiz(good.id, "someone-else")).rejects.toMatchObject({ status: 404 });

    const profile = await api.profile(student);
    expect(profile.totals).toMatchObject({ quizzes_completed: 2, questions_answered: 4, correct_answers: 2 });
    expect(profile.topics.length).toBeGreaterThan(0);
    expect(profile.topics[0].history).toHaveLength(2);
    const recommendations = await api.recommendations(student);
    expect(recommendations.length).toBeGreaterThan(0);
    const action = recommendations[0].actions.find((a) => a.type === "generate_quiz");
    expect(action?.request).toBeDefined();
    const followUp = await api.generateQuiz(action!.request as never);  // the backend's own suggested request is accepted
    expect(followUp.questions.length).toBeGreaterThan(0);
  });

  it("quiz: invalid request is a readable 422", async () => {
    const error = await api.generateQuiz({ student_id: "s", course_id: "math", question_count: 0, question_types: ["mcq"] }).catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(422);
    expect(error.message).toContain("question_count");
  });

  it("an unknown conversation id gives an empty history, not a crash", async () => {
    expect((await api.history("does-not-exist")).messages).toEqual([]);
  });
});
