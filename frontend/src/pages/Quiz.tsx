import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Markdown } from "../components/Markdown";
import { PageLink } from "../components/PageViewer";
import { Badge, Button, Card, Empty, ErrorBanner, Spinner, field } from "../components/ui";
import { api } from "../lib/api";
import type { Difficulty, GenerateQuizRequest, Quiz, QuizListItem, QuizQuestion, QuizResult, QuestionType, StudentListItem } from "../lib/types";
import { useApp } from "../state/AppState";

const TYPE_LABELS: Record<QuestionType, string> = { mcq: "Multiple choice", true_false: "True / False", short_answer: "Short answer" };

/** Up to two hints for a question that is still open. They never contain the answer and do not change the score. */
function QuestionHints({ quizId, question, studentId, disabled }: { quizId: string; question: QuizQuestion; studentId: string; disabled: boolean }) {
  const [hints, setHints] = useState<string[]>(question.hints ?? []);
  const [remaining, setRemaining] = useState(2 - (question.hints?.length ?? 0));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const ask = async () => {
    setBusy(true); setError(null);
    try {
      const result = await api.quizHint(quizId, question.id, studentId);
      setHints(result.hints);
      setRemaining(result.remaining);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mt-3 space-y-2">
      {hints.map((hint, index) => (
        <div key={index} role="status" className="rounded-lg border border-brand-100 bg-brand-50 p-3 text-sm">
          <p className="mb-1 text-xs font-semibold text-brand-700">Hint {index + 1}</p>
          <Markdown>{hint}</Markdown>
        </div>
      ))}
      <ErrorBanner error={error} />
      {remaining > 0 && (
        <Button variant="secondary" disabled={busy || disabled} onClick={() => void ask()}>
          {busy ? "Writing a hint…" : hints.length ? "Another hint" : "Give me a hint"}
        </Button>
      )}
    </div>
  );
}

function QuestionCard({
  index, question, courseId, answer, onAnswer, evaluation, disabled, hints,
}: {
  index: number; question: QuizQuestion; courseId: string; answer: string; onAnswer: (value: string) => void;
  evaluation?: QuizResult["evaluations"][number]; disabled: boolean; hints?: ReactNode;
}) {
  const choices = question.question_type === "true_false" ? ["true", "false"] : question.options;
  return (
    <Card>
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <Badge tone="indigo">Question {index + 1}</Badge>
        <Badge>{TYPE_LABELS[question.question_type]}</Badge>
        <Badge>{question.difficulty}</Badge>
        {evaluation ? (
          <PageLink courseId={courseId} filename={question.source_filename} page={question.source_page}>{`Open page ${question.source_page} in the book`}</PageLink>
        ) : (
          <span className="text-xs text-slate-400">Course page {question.source_page}</span>
        )}
        {evaluation && (
          <Badge tone={evaluation.is_correct ? "green" : "red"}>
            {evaluation.is_correct ? "Correct" : "Incorrect"} · {evaluation.score}/{evaluation.max_score}
          </Badge>
        )}
      </div>
      <Markdown>{question.question_text}</Markdown>
      {evaluation?.submitted_answer !== undefined && (
        <p className="mt-3 text-sm text-slate-600">{evaluation.submitted_answer ? "Answer given:" : "No answer was given."}</p>
      )}
      {question.question_type === "short_answer" ? (
        <textarea
          aria-label={`Answer to question ${index + 1}`}
          className={`${field} mt-3`}
          rows={3}
          value={answer}
          disabled={disabled}
          placeholder="Écris ta réponse…"
          onChange={(event) => onAnswer(event.target.value)}
        />
      ) : (
        <fieldset className="mt-3 space-y-2" disabled={disabled}>
          <legend className="sr-only">Choices for question {index + 1}</legend>
          {choices.map((choice) => (
            <label
              key={choice}
              className={`flex cursor-pointer items-start gap-2 rounded-lg border px-3 py-2 text-sm ${answer === choice ? "border-brand-500 bg-brand-50" : "border-slate-200 hover:bg-slate-50"}`}
            >
              <input type="radio" className="mt-1" name={question.id} checked={answer === choice} onChange={() => onAnswer(choice)} />
              <Markdown>{choice}</Markdown>
            </label>
          ))}
        </fieldset>
      )}
      {hints}
      {evaluation && (
        <div className={`mt-3 rounded-lg border p-3 text-sm ${evaluation.is_correct ? "border-emerald-200 bg-emerald-50" : "border-red-200 bg-red-50"}`}>
          <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">Feedback from the backend grader</p>
          <Markdown>{evaluation.feedback}</Markdown>
          {evaluation.missing_concepts.length > 0 && (
            <p className="mt-2 text-xs text-slate-600">Missing concepts: {evaluation.missing_concepts.join(", ")}</p>
          )}
          {evaluation.correct_answer && !evaluation.is_correct && (
            <div className="mt-3 border-t border-red-200 pt-3">
              {!evaluation.feedback.includes(evaluation.correct_answer) && <><p className="mb-1 text-xs font-semibold text-slate-600">Correct answer</p><Markdown>{evaluation.correct_answer}</Markdown></>}
              {evaluation.explanation && evaluation.explanation !== evaluation.feedback && <><p className="mb-1 mt-2 text-xs font-semibold text-slate-600">Explanation</p><Markdown>{evaluation.explanation}</Markdown></>}
            </div>
          )}
        </div>
      )}
    </Card>
  );
}

export function QuizPage({ openId, onOpened }: { openId?: string | null; onOpened?: () => void }) {
  const { settings, updateSettings } = useApp();
  const [form, setForm] = useState({ topic: "", difficulty: "auto" as Difficulty | "auto", count: 3, types: ["mcq", "short_answer"] as QuestionType[] });
  const [quiz, setQuiz] = useState<Quiz | null>(null);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [result, setResult] = useState<QuizResult | null>(null);
  const [busy, setBusy] = useState<"generate" | "submit" | "open" | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [lastRequest, setLastRequest] = useState<(() => Promise<void>) | null>(null);
  const [list, setList] = useState<QuizListItem[] | null>(null);
  /** Whose history is shown. A quiz is always opened, answered and graded as its own student. */
  const [viewed, setViewed] = useState(settings.studentId.trim());
  const [students, setStudents] = useState<StudentListItem[]>([]);
  const [owner, setOwner] = useState(settings.studentId.trim());
  const [listError, setListError] = useState<unknown>(null);

  const refreshList = useCallback(async () => {
    if (!viewed) return;
    try {
      setList(await api.listQuizzes(viewed));
      setListError(null);
    } catch (e) {
      setListError(e);
    }
    api.students().then(setStudents, () => undefined); // without the list, the current student is still usable
  }, [viewed]);
  // Load the quiz list on mount and when another student is chosen.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void refreshList(); }, [refreshList]);

  const generate = async () => {
    const body: GenerateQuizRequest = {
      student_id: settings.studentId.trim(), course_id: settings.courseId.trim(),
      question_count: form.count, question_types: form.types,
      ...(form.topic.trim() ? { topic: form.topic.trim() } : {}),
      ...(form.difficulty !== "auto" ? { difficulty: form.difficulty } : {}),
    };
    const attempt = async () => {
      setBusy("generate"); setError(null); setResult(null); setQuiz(null); setAnswers({});
      try {
        setQuiz(await api.generateQuiz(body));
        setOwner(body.student_id);
        if (viewed === body.student_id) void refreshList();
        else { setList(null); setViewed(body.student_id); }
      } catch (e) {
        setError(e);
      } finally {
        setBusy(null);
      }
    };
    setLastRequest(() => attempt);
    await attempt();
  };

  const submit = async () => {
    if (!quiz) return;
    const attempt = async () => {
      setBusy("submit"); setError(null);
      try {
        setResult(await api.submitQuiz(quiz.id, owner, answers));
        setQuiz({ ...quiz, status: "completed" });
        void refreshList();
      } catch (e) {
        setError(e);
      } finally {
        setBusy(null);
      }
    };
    setLastRequest(() => attempt);
    await attempt();
  };

  const open = async (id: string, student: string) => {
    setBusy("open"); setError(null); setResult(null); setAnswers({});
    try {
      const loaded = await api.getQuiz(id, student);
      const results = loaded.status === "completed" ? await api.quizResults(id, student) : null;
      setOwner(student);
      setQuiz(loaded);
      setResult(results);
      setAnswers(Object.fromEntries((results?.evaluations ?? []).map((item) => [item.question_id, item.submitted_answer ?? ""])));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(null);
    }
  };

  useEffect(() => {
    if (openId) {
      // Opening a quiz requested from another tab (e.g. a recommendation).
      // eslint-disable-next-line react-hooks/set-state-in-effect
      void open(openId, settings.studentId.trim()).then(() => onOpened?.());
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [openId]);

  const toggleType = (type: QuestionType) =>
    setForm((current) => ({
      ...current,
      types: current.types.includes(type) ? current.types.filter((t) => t !== type) : [...current.types, type],
    }));
  const evaluations = new Map(result?.evaluations.map((item) => [item.question_id, item]));
  const completed = quiz?.status === "completed";
  const allAnswered = quiz ? quiz.questions.every((question) => (answers[question.id] ?? "").trim() !== "") : false;
  const canGenerate = busy === null && form.types.length > 0 && settings.studentId.trim() !== "" && settings.courseId.trim() !== "";

  return (
    <div className="mx-auto grid max-w-5xl gap-5 p-4 lg:grid-cols-[18rem_1fr]">
      <div className="space-y-4">
        <Card>
          <h2 className="mb-3 font-semibold">Generate a quiz</h2>
          <div className="space-y-3 text-sm">
            <label className="block">Student id
              <input list="known-students" className={field} value={settings.studentId} onChange={(e) => updateSettings({ studentId: e.target.value })} />
            </label>
            <datalist id="known-students">{students.map((item) => <option key={item.student_id} value={item.student_id} />)}</datalist>
            <label className="block">Course id
              <input className={field} value={settings.courseId} onChange={(e) => updateSettings({ courseId: e.target.value.trim() })} />
            </label>
            <label className="block">Topic <span className="text-slate-400">(optional)</span>
              <input className={field} placeholder="ex. dérivée seconde" value={form.topic} onChange={(e) => setForm({ ...form, topic: e.target.value })} />
            </label>
            <label className="block">Difficulty
              <select className={field} value={form.difficulty} onChange={(e) => setForm({ ...form, difficulty: e.target.value as Difficulty | "auto" })}>
                <option value="auto">Automatic (from your mastery)</option>
                <option value="easy">Easy</option><option value="medium">Medium</option><option value="hard">Hard</option>
              </select>
            </label>
            <label className="block">Questions (1–50)
              <input type="number" min={1} max={50} className={field} value={form.count}
                onChange={(e) => setForm({ ...form, count: Math.min(50, Math.max(1, Number(e.target.value) || 1)) })} />
            </label>
            <fieldset>
              <legend className="mb-1">Question types</legend>
              {(Object.keys(TYPE_LABELS) as QuestionType[]).map((type) => (
                <label key={type} className="mr-3 inline-flex items-center gap-1.5">
                  <input type="checkbox" checked={form.types.includes(type)} onChange={() => toggleType(type)} />{TYPE_LABELS[type]}
                </label>
              ))}
            </fieldset>
            <Button className="w-full" onClick={() => void generate()} disabled={!canGenerate}>
              {busy === "generate" ? "Generating…" : "Generate quiz"}
            </Button>
          </div>
        </Card>
        <Card>
          <div className="mb-2 flex items-center justify-between">
            <h2 className="font-semibold">Quiz history</h2>
            <Button variant="ghost" onClick={() => void refreshList()}>Refresh</Button>
          </div>
          <label className="mb-3 block text-sm">Student
            <select className={field} value={viewed} onChange={(e) => { setList(null); setViewed(e.target.value); }}>
              {[...new Set([viewed, settings.studentId.trim(), ...students.map((item) => item.student_id)])].filter(Boolean).sort().map((id) => {
                const known = students.find((item) => item.student_id === id);
                return <option key={id} value={id}>{known ? `${id} (${known.quizzes})` : id}</option>;
              })}
            </select>
          </label>
          <ErrorBanner error={listError} />
          {list && list.length === 0 && <p className="text-sm text-slate-500">No quizzes yet for this student.</p>}
          <ul className="space-y-1.5">
            {list?.map((item) => (
              <li key={item.id}>
                <button className="w-full rounded-lg border border-slate-200 px-3 py-2 text-left text-sm hover:border-brand-500" aria-current={quiz?.id === item.id ? "true" : undefined} onClick={() => void open(item.id, viewed)}>
                  <span className="flex items-baseline justify-between gap-2">
                    <span className="truncate font-medium">{item.title}</span>
                    {item.percentage != null && <span className="font-semibold tabular-nums">{Math.round(item.percentage)}%</span>}
                  </span>
                  <span className="text-xs text-slate-500">
                    {item.course_id} · {item.status === "completed" ? `${item.correct ?? "?"} of ${item.questions ?? "?"} right` : "not finished"} · {new Date(item.completed_at ?? item.created_at).toLocaleDateString()}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </Card>
      </div>

      <div className="space-y-4">
        <ErrorBanner error={error} onRetry={lastRequest ? () => void lastRequest() : undefined} />
        {busy === "generate" && <Spinner label="Generating and validating questions… this can take up to a minute" />}
        {busy === "submit" && <Spinner label="Grading your answers…" />}
        {!quiz && busy === null && !error && (
          <Empty title="No quiz open">Generate a quiz, or open one from the list. Grading is done by the backend.</Empty>
        )}
        {quiz && (
          <>
            <Card>
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-lg font-semibold">{quiz.title}</h2>
                <Badge tone={completed ? "green" : "amber"}>{completed ? "Completed" : "In progress"}</Badge>
                <Badge>{quiz.difficulty}</Badge>
                <Badge tone="slate">Student: {owner}</Badge>
              </div>
              {quiz.difficulty_reason && <p className="mt-1 text-sm text-slate-600">{quiz.adaptive_difficulty ? "Difficulty chosen automatically: " : ""}{quiz.difficulty_reason}</p>}
              {quiz.math_validation ? (
                <p className="mt-2 text-sm text-slate-600" data-testid="math-validation">
                  Math validation: {quiz.math_validation.verified_questions} question(s) verified by an independent solver,{" "}
                  {quiz.math_validation.unverified_questions} not machine-verifiable (free-text answers).
                  {!quiz.math_validation.checked_by_solver && " The solver pass did not run."}
                </p>
              ) : (
                <p className="mt-2 text-xs text-slate-400">No math validation reported (non-math course).</p>
              )}
            </Card>
            {quiz.questions.map((question, index) => (
              <QuestionCard
                key={question.id} index={index} question={question} courseId={quiz.course_id} answer={answers[question.id] ?? ""}
                onAnswer={(value) => setAnswers((current) => ({ ...current, [question.id]: value }))}
                evaluation={evaluations.get(question.id)} disabled={completed || busy !== null}
                hints={!completed && <QuestionHints quizId={quiz.id} question={question} studentId={owner} disabled={busy !== null} />}
              />
            ))}
            {!completed && (
              <Button onClick={() => void submit()} disabled={!allAnswered || busy !== null}>
                {allAnswered ? "Submit answers" : "Answer every question to submit"}
              </Button>
            )}
            {result && (
              <Card className="border-brand-100 bg-brand-50">
                <p className="text-sm text-slate-600">Score</p>
                <p className="text-3xl font-semibold" data-testid="score">{result.total_score} / {result.max_score}</p>
                <p className="text-sm text-slate-600">{Math.round(result.percentage)}%{result.correct_answers !== undefined ? ` · ${result.correct_answers} correct, ${result.incorrect_answers ?? 0} incorrect` : ""}</p>
              </Card>
            )}
          </>
        )}
      </div>
    </div>
  );
}
