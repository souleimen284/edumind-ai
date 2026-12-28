import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { addDays, average, byDay, dayKey, monday, sevenDays, streak, summary, trend } from "../lib/progress";
import type { ReportQuiz } from "../lib/types";
import { mockFetch } from "./helpers";

const NOW = new Date(2026, 11, 30, 18, 0); // a Wednesday, local time
/** A quiz taken `ago` local days before NOW. */
const quiz = (ago: number, percentage: number, questions = 4): ReportQuiz => ({
  quiz_id: `${ago}-${percentage}`, title: `Quiz ${percentage}`, topic: "ondes", difficulty: "easy", questions,
  correct: Math.round((percentage / 100) * questions), percentage, completed_at: addDays(NOW, -ago).toISOString(),
});

describe("progress maths", () => {
  it("finds the Monday of a week, and the seven days that end today", () => {
    expect(dayKey(monday(NOW))).toBe("2026-12-28");
    expect(dayKey(monday(new Date(2027, 0, 3)))).toBe("2026-12-28");
    expect(sevenDays(NOW).map(dayKey)).toEqual(["2026-12-24", "2026-12-25", "2026-12-26", "2026-12-27", "2026-12-28", "2026-12-29", "2026-12-30"]);
    expect(sevenDays(NOW, 1).map(dayKey)[6]).toBe("2026-12-23");
  });

  it("groups quizzes by the student's local day and weighs questions equally", () => {
    const lateEvening = { ...quiz(0, 100), completed_at: new Date(2026, 11, 29, 23, 50).toISOString() };
    const days = byDay([lateEvening, quiz(0, 50, 2), quiz(0, 80, 8), { ...quiz(0, 10), completed_at: null }]);
    expect([...days.keys()].sort()).toEqual(["2026-12-29", "2026-12-30"]);
    expect(days.get("2026-12-30")).toMatchObject({ quizzes: 2, questions: 10, percentage: 74 });
    expect(average([])).toBeNull();
  });

  it("counts days in a row, still alive before today's quiz", () => {
    expect(streak(byDay([quiz(0, 50), quiz(1, 50), quiz(2, 50), quiz(4, 50)]), NOW)).toBe(3);
    expect(streak(byDay([quiz(1, 50), quiz(2, 50)]), NOW)).toBe(2);
    expect(streak(byDay([quiz(2, 50)]), NOW)).toBe(0);
  });

  it("compares the last seven days with what came before, and says so honestly", () => {
    expect(trend([quiz(7, 40), quiz(6, 70)], NOW)).toEqual({ recent: 70, earlier: 40, change: 30 });
    expect(summary(trend([quiz(20, 40), quiz(1, 70)], NOW))).toMatch(/improving: 30 points/);
    expect(summary(trend([quiz(20, 80), quiz(1, 60)], NOW))).toMatch(/20 points lower/);
    expect(summary(trend([quiz(20, 60), quiz(1, 62)], NOW))).toMatch(/steady/);
    expect(summary(trend([quiz(1, 60)], NOW))).toMatch(/first results/);
    expect(summary(trend([quiz(20, 60)], NOW))).toMatch(/No quiz in the last 7 days/);
  });
});

describe("Learning page: progress over time", () => {
  beforeEach(() => { window.history.replaceState(null, "", "/#dashboard"); vi.useFakeTimers({ now: NOW, toFake: ["Date"] }); });
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

  const totals = { quizzes_completed: 2, questions_answered: 8, correct_answers: 5, overall_percentage: 60 };
  const report = (extra = {}) => ({
    student_id: "student-1", course_id: "math", quizzes: [quiz(9, 40), quiz(2, 75)], reviews: [{ reviewed_at: null, fixed: true }],
    chapters: [{ title: "Limites", filename: "b.pdf", first_page: 7, questions: 4, correct: 3 }, { title: "Dérivabilité", filename: "b.pdf", first_page: 35, questions: 0, correct: 0 }],
    next_chapters: ["Dérivabilité"], ...extra,
  });
  const open = (body: object) => {
    const result = mockFetch([
      { method: "GET", match: /\/courses$/, body: { courses: [{ course_id: "math" }, { course_id: "physique" }] } },
      { method: "GET", match: /\/report/, body },
      { method: "GET", match: /profile/, body: { student_id: "student-1", course_id: "math", totals, topics: [], attention_topics: [], quiz_history: [] } },
      { method: "GET", match: /recommendations/, body: [] },
      { method: "POST", match: /quizzes\/generate$/, body: { id: "q9", title: "Quiz dérivabilité", course_id: "math", topic: "Dérivabilité", difficulty: "easy", status: "pending", questions: [] } },
      { method: "GET", match: /\/quizzes\/q9\?/, body: { id: "q9", title: "Quiz dérivabilité", course_id: "math", topic: "Dérivabilité", difficulty: "easy", status: "pending", questions: [] } },
      { method: "GET", match: /\/quizzes\?/, body: [] },
    ]);
    render(<App />);
    return result;
  };

  it("shows each of the last days, with 'no quiz' said plainly, and earlier ones on request", async () => {
    const user = userEvent.setup();
    open(report());
    const week = await screen.findByRole("list", { name: "Score for each day" });
    const labels = () => within(week).getAllByRole("listitem").map((item) => item.getAttribute("aria-label"));
    expect(labels()).toHaveLength(7);
    expect(labels()[4]).toBe("Monday 28 December: 75%, 1 quiz, 3 of 4 questions right. Good");
    expect(labels()[5]).toMatch(/Tuesday 29 December: no quiz/);
    expect(labels()[6]).toMatch(/Wednesday 30 December: no quiz/);
    expect(screen.getByTestId("headline-score")).toHaveTextContent("75%");
    expect(screen.getByText(/improving: 35 points/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Previous 7 days" }));
    expect(labels()[4]).toMatch(/Monday 21 December: 40%/);
  });

  it("reads out a quiz of the score line from the keyboard", async () => {
    const user = userEvent.setup();
    open(report());
    const chart = await screen.findByRole("img", { name: "Quiz scores, oldest first: 40%, 75%" });
    chart.focus();
    await user.keyboard("{ArrowLeft}");
    expect(screen.getByText(/Quiz 40 ·/)).toBeInTheDocument();
  });

  it("suggests the next chapter and starts its quiz, asking for one subject at a time", async () => {
    const user = userEvent.setup();
    const { calls } = open(report());
    expect(await screen.findByText("What to learn next")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Try a first quiz" }));
    expect(await screen.findByText("Quiz dérivabilité")).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST")?.body).toMatchObject({ course_id: "math", topic: "Dérivabilité" });
    expect(calls.find((c) => c.url.includes("/report"))?.url).toBe("/api/students/student-1/report?course_id=math");
  });

  it("does not draw empty graphs for a new student, but says where to start", async () => {
    open(report({ quizzes: [], reviews: [] }));
    expect(await screen.findByText("Where to start")).toBeInTheDocument();
    expect(screen.queryByText("Day by day")).toBeNull();
  });
});
