import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { mockFetch, type Route } from "./helpers";

afterEach(() => { vi.unstubAllGlobals(); });

const lesson = {
  topic: "ondes", course_id: "physique", goal: "Tu sauras calculer une célérité.",
  key_ideas: [{ title: "Célérité", text: "La vitesse de l'onde.", page: 192, filename: "p.pdf" }, { title: "Retard", text: "Le temps mis.", page: null, filename: null }],
  corrections: [{ mistake: "Tu as multiplié.", correction: "Il faut diviser." }],
  example: { problem: "Calculer v.", steps: ["Écrire la formule.", "Remplacer."], result: "v = 10 m/s" },
  cards: [{ front: "Question A", back: "Réponse A" }, { front: "Question B", back: "Réponse B" }],
};
const recommendation = {
  priority: "high", type: "review_and_practice", course_id: "physique", topic: "ondes", recommendation: "Revois les ondes.", reason: "", sources: [],
  actions: [{ type: "generate_quiz", request: { student_id: "student-1", course_id: "physique", topic: "ondes", question_count: 5, question_types: ["mcq"] } }],
};
const totals = { quizzes_completed: 1, questions_answered: 3, correct_answers: 0, overall_percentage: 0 };
const learning: Route[] = [
  { method: "GET", match: /\/report/, body: { student_id: "student-1", course_id: "math", quizzes: [], reviews: [], chapters: [], next_chapters: [] } },
  { method: "GET", match: /profile/, body: { student_id: "student-1", course_id: null, totals, topics: [], attention_topics: [], quiz_history: [] } },
  { method: "GET", match: /recommendations/, body: [recommendation] },
];

describe("study a weak topic", () => {
  async function openLesson(study: Omit<Route, "method" | "match">) {
    window.history.replaceState(null, "", "/#dashboard");
    const user = userEvent.setup();
    const result = mockFetch([...learning, { method: "POST", match: /\/students\/student-1\/study$/, ...study }]);
    render(<App />);
    expect(await screen.findByText("You are weak in ondes")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Study this part" }));
    return { user, ...result };
  }

  it("teaches first: ideas with their page, the student's mistake, then an example one step at a time", async () => {
    const { user, calls } = await openLesson({ body: lesson });
    expect(await screen.findByText("Tu sauras calculer une célérité.")).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ course_id: "physique", topic: "ondes" });
    expect(screen.getAllByRole("button", { name: /See it in the book/ })).toHaveLength(1);
    expect(screen.getByText("Il faut diviser.")).toBeInTheDocument();
    expect(screen.queryByText("Écrire la formule.")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Show the first step" }));
    expect(screen.getByText("Écrire la formule.")).toBeInTheDocument();
    expect(screen.queryByText("Remplacer.")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Show the next step" }));
    expect(screen.queryByText("v = 10 m/s")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Show the result" }));
    expect(screen.getByText("v = 10 m/s")).toBeInTheDocument();
  });

  it("brings back the memory cards that were not known", async () => {
    const { user } = await openLesson({ body: lesson });
    await screen.findByText("Question A");
    expect(screen.queryByText("Réponse A")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Turn the card" }));
    expect(screen.getByText("Réponse A")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Not yet/ }));
    for (const card of ["Question B", "Question A"]) {
      expect(screen.getByText(card)).toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: "Turn the card" }));
      await user.click(screen.getByRole("button", { name: "I knew it" }));
    }
    expect(screen.getByText("You know all 2 cards.")).toBeInTheDocument();
  });

  it("opens the tutor on the right course with a question ready, without sending it", async () => {
    const { user, calls } = await openLesson({ body: lesson });
    await user.click(await screen.findByRole("button", { name: "Ask the tutor" }));
    expect(screen.getByLabelText("Your question")).toHaveValue("Explique-moi simplement : ondes. Je n'ai pas encore bien compris.");
    expect(screen.getByRole("combobox", { name: "Course" })).toHaveValue("physique");
    expect(calls.some((c) => c.url.includes("/conversations"))).toBe(false);
  });

  it("explains a failure and can try again", async () => {
    const replies = [{ status: 422, body: { detail: "The lesson could not be prepared this time." } }, { body: lesson }];
    const { user } = await openLesson({ handler: () => replies.shift()! });
    await user.click(await screen.findByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Tu sauras calculer une célérité.")).toBeInTheDocument();
  });
});

describe("changing subject", () => {
  it("ignores a slow answer for the subject that was left", async () => {
    window.history.replaceState(null, "", "/#dashboard");
    const user = userEvent.setup();
    let release = () => {};
    const slow = new Promise<void>((resolve) => { release = resolve; });
    const forCourse = (url: string) => (url.includes("course_id=physique") ? "physique" : "math");
    mockFetch([
      { method: "GET", match: /\/courses$/, body: { courses: [{ course_id: "math" }, { course_id: "physique" }] } },
      { method: "GET", match: /recommendations/, handler: async (url) => {
        if (forCourse(url) === "math") await slow;
        return { body: [{ ...recommendation, topic: `sujet ${forCourse(url)}` }] };
      } },
      ...learning.slice(0, 2),
    ]);
    render(<App />);
    await screen.findByRole("option", { name: "physique" });
    await user.selectOptions(screen.getByRole("combobox", { name: "Subject" }), "physique");
    expect(await screen.findByText("You are weak in sujet physique")).toBeInTheDocument();
    release();
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(screen.queryByText("You are weak in sujet math")).toBeNull();
  });
});

describe("quiz history by student", () => {
  it("shows the quizzes of the chosen student and what they answered", async () => {
    window.history.replaceState(null, "", "/#quiz");
    const user = userEvent.setup();
    const item = (id: string, title: string, percentage: number) => ({ id, title, course_id: "math", status: "completed", created_at: "2026-12-28T10:00:00Z", completed_at: "2026-12-28T10:05:00Z", questions: 1, correct: percentage ? 1 : 0, percentage });
    mockFetch([
      { method: "GET", match: /\/students$/, body: [{ student_id: "sara", name: "Sara Trabelsi", quizzes: 1, completed: 1, last_active: null }, { student_id: "student-1", name: "student-1", quizzes: 1, completed: 1, last_active: null }] },
      { method: "GET", match: /\/quizzes\?student_id=student-1/, body: [item("q1", "Quiz à moi", 100)] },
      { method: "GET", match: /\/quizzes\?student_id=sara/, body: [item("q2", "Quiz de Sara", 0)] },
      { method: "GET", match: /\/quizzes\/q2\/results\?student_id=sara/, body: { quiz_id: "q2", total_score: 0, max_score: 10, percentage: 0, evaluations: [{ question_id: "a", submitted_answer: "Un", correct_answer: "Deux", explanation: "Car 1 + 1.", score: 0, max_score: 10, is_correct: false, feedback: "Non.", missing_concepts: [] }] } },
      { method: "GET", match: /\/quizzes\/q2\?student_id=sara/, body: { id: "q2", title: "Quiz de Sara", course_id: "math", topic: null, difficulty: "easy", status: "completed", questions: [{ id: "a", question_text: "1 + 1 ?", question_type: "mcq", topic: "t", difficulty: "easy", options: ["Un", "Deux"], source_filename: "b.pdf", source_page: 4 }] } },
    ]);
    render(<App />);
    expect(await screen.findByRole("button", { name: /Quiz à moi/ })).toHaveTextContent("100%");
    await user.click(screen.getByRole("button", { name: "Student student-1" }));
    await user.type(screen.getByRole("textbox", { name: "Search a student" }), "trabel{Enter}");
    expect(screen.queryByText("Quiz à moi")).toBeNull();
    await user.click(await screen.findByRole("button", { name: /Quiz de Sara.*0 of 1 right/ }));
    expect(await screen.findByText("Student: Sara Trabelsi")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Un" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "Un" })).toBeDisabled();
    const answer = screen.getByText("Correct answer").parentElement!;
    expect(within(answer).getByText("Deux")).toBeInTheDocument();
    expect(within(answer).getByText("Car 1 + 1.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /hint|Submit/i })).toBeNull();
  });
});

describe("adding a student", () => {
  const amine = { student_id: "amine", name: "Amine", quizzes: 2, completed: 2, last_active: null };
  const empty = { method: "GET" as const, match: /\/mistakes$/, body: { total: 0, open: 0, fixed: 0, mistakes: [] } };

  it("offers the searched name when nobody has it, then selects the new student", async () => {
    window.history.replaceState(null, "", "/#dashboard");
    const user = userEvent.setup();
    const list = [amine];
    const { calls } = mockFetch([
      { method: "POST", match: /\/students$/, handler: async () => {
        const added = { student_id: "eleonore", name: "Éléonore", quizzes: 0, completed: 0, last_active: null };
        list.push(added);
        return { status: 201, body: added };
      } },
      { method: "GET", match: /\/students$/, handler: async () => ({ body: [...list] }) },
      ...learning.slice(0, 2), empty,
    ]);
    render(<App />);
    await user.click(await screen.findByRole("button", { name: /^Student / }));
    expect(await screen.findByRole("button", { name: /^Amine/ })).toHaveTextContent("2 finished quizzes");
    await user.type(screen.getByRole("textbox", { name: "Search a student" }), "Éléonore");
    await user.click(screen.getByRole("button", { name: "Add a student" }));
    expect(screen.getByLabelText("Name of the new student")).toHaveValue("Éléonore");
    await user.click(screen.getByRole("button", { name: "Add" }));
    expect(await screen.findByRole("button", { name: "Student Éléonore" })).toBeInTheDocument();
    expect(calls.find((call) => call.method === "POST")?.body).toEqual({ name: "Éléonore" });
    await waitFor(() => expect(calls.some((call) => call.url.includes("/students/eleonore/profile"))).toBe(true));
  });

  it("keeps the form open with the reason when the name is taken, and Escape closes it", async () => {
    window.history.replaceState(null, "", "/#quiz");
    const user = userEvent.setup();
    mockFetch([
      { method: "POST", match: /\/students$/, status: 409, body: { detail: "Amine is already in the list." } },
      { method: "GET", match: /\/students$/, body: [amine] },
      { method: "GET", match: /\/quizzes\?student_id/, body: [] },
    ]);
    render(<App />);
    await user.click(await screen.findByRole("button", { name: /^Student / }));
    await user.click(screen.getByRole("button", { name: "Add a student" }));
    await user.type(screen.getByLabelText("Name of the new student"), "Amine");
    await user.click(screen.getByRole("button", { name: "Add" }));
    expect(await screen.findByText(/already in the list/)).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});
