import { useCallback, useEffect, useRef, useState } from "react";
import { Markdown } from "../components/Markdown";
import { PageLink } from "../components/PageViewer";
import { StudentPicker, useStudents } from "../components/StudentPicker";
import { Badge, Button, Card, Empty, ErrorBanner, Spinner, field } from "../components/ui";
import { api } from "../lib/api";
import type { Mistake, MistakeNotebook, RetryResult } from "../lib/types";
import { useApp } from "../state/AppState";

function MistakeCard({ mistake, studentId, onRetried }: { mistake: Mistake; studentId: string; onRetried: () => void }) {
  const [trying, setTrying] = useState(false);
  const [showAnswer, setShowAnswer] = useState(false);
  const [answer, setAnswer] = useState("");
  const [result, setResult] = useState<RetryResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const choices = mistake.question_type === "true_false" ? ["true", "false"] : mistake.options;

  const submit = async () => {
    setBusy(true); setError(null);
    try {
      setResult(await api.retryMistake(studentId, mistake.question_id, answer));
      setTrying(false);
      onRetried();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card>
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <Badge tone={mistake.fixed ? "green" : "amber"}>{mistake.fixed ? "Fixed" : "To review"}</Badge>
        <Badge>{mistake.topic}</Badge>
        <span className="text-xs text-slate-400">
          {mistake.course_id} · {new Date(mistake.answered_at).toLocaleDateString()}
          {mistake.tries > 0 && ` · tried again ${mistake.tries} time${mistake.tries > 1 ? "s" : ""}`}
        </span>
      </div>
      <Markdown>{mistake.question_text}</Markdown>
      <div className="mt-2 flex flex-wrap items-baseline gap-1.5 text-sm text-slate-600">
        <span>Your answer in the quiz:</span>
        {mistake.your_answer ? <Markdown>{mistake.your_answer}</Markdown> : <em>no answer</em>}
      </div>

      {trying && (
        <div className="mt-3 space-y-2">
          {mistake.question_type === "short_answer" ? (
            <textarea aria-label="Your new answer" className={field} rows={3} value={answer} disabled={busy}
              onChange={(event) => setAnswer(event.target.value)} />
          ) : (
            <fieldset className="space-y-2" disabled={busy}>
              <legend className="sr-only">Choices</legend>
              {choices.map((choice) => (
                <label key={choice} className={`flex cursor-pointer items-start gap-2 rounded-lg border px-3 py-2 text-sm ${answer === choice ? "border-brand-500 bg-brand-50" : "border-slate-200 hover:bg-slate-50"}`}>
                  <input type="radio" className="mt-1" name={`retry-${mistake.question_id}`} checked={answer === choice} onChange={() => setAnswer(choice)} />
                  <Markdown>{choice}</Markdown>
                </label>
              ))}
            </fieldset>
          )}
          <ErrorBanner error={error} />
        </div>
      )}
      {result && !trying && (
        <div role="status" className={`mt-3 rounded-lg border p-3 text-sm ${result.fixed ? "border-emerald-200 bg-emerald-50" : "border-red-200 bg-red-50"}`}>
          <p className="font-medium">{result.fixed ? "Correct this time." : "Not yet. Try again, or read the explanation."}</p>
          {result.feedback && <div className="mt-1"><Markdown>{result.feedback}</Markdown></div>}
        </div>
      )}
      {showAnswer && !trying && (
        <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm">
          <p className="mb-1 text-xs font-semibold text-slate-500">Correct answer</p>
          <Markdown>{mistake.correct_answer}</Markdown>
          <p className="mb-1 mt-3 text-xs font-semibold text-slate-500">Explanation</p>
          <Markdown>{mistake.explanation}</Markdown>
        </div>
      )}

      <div className="mt-3 flex flex-wrap items-center gap-2">
        {trying ? (
          <>
            <Button disabled={busy || !answer.trim()} onClick={() => void submit()}>{busy ? "Checking…" : "Check my answer"}</Button>
            <Button variant="ghost" disabled={busy} onClick={() => setTrying(false)}>Cancel</Button>
          </>
        ) : (
          <>
            <Button variant={mistake.fixed ? "secondary" : "primary"}
              onClick={() => { setTrying(true); setShowAnswer(false); setResult(null); setAnswer(""); setError(null); }}>
              Try again
            </Button>
            <Button variant="ghost" aria-expanded={showAnswer} onClick={() => setShowAnswer(!showAnswer)}>
              {showAnswer ? "Hide explanation" : "Show explanation"}
            </Button>
          </>
        )}
        <PageLink className="ml-auto" courseId={mistake.course_id} filename={mistake.source_filename} page={mistake.source_page}>
          {`Open page ${mistake.source_page} in the book`}
        </PageLink>
      </div>
    </Card>
  );
}

export function MistakesPage() {
  const { settings } = useApp();
  const students = useStudents();
  const studentId = settings.studentId.trim();
  const [notebook, setNotebook] = useState<MistakeNotebook | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [topic, setTopic] = useState("");

  const [shownFor, setShownFor] = useState(studentId);
  if (shownFor !== studentId) { setShownFor(studentId); setNotebook(null); setTopic(""); setError(null); }
  const latest = useRef(0);

  const refresh = useCallback(async () => {
    const request = ++latest.current;
    if (!studentId) return;
    try {
      const loaded = await api.mistakes(studentId);
      if (request !== latest.current) return; // another student was chosen meanwhile
      setNotebook(loaded);
      setError(null);
    } catch (e) {
      if (request === latest.current) setError(e);
    }
  }, [studentId]);
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void refresh(); }, [refresh]);

  const topics = [...new Set(notebook?.mistakes.map((m) => m.topic))].sort();
  // Keep the order the page was opened with, so a card does not jump away the moment it is fixed.
  const [order, setOrder] = useState<string[]>([]);
  const ids = notebook?.mistakes.map((m) => m.question_id) ?? [];
  if (ids.some((id) => !order.includes(id))) setOrder(ids);
  const shown = (notebook?.mistakes ?? [])
    .filter((m) => !topic || m.topic === topic)
    .sort((a, b) => order.indexOf(a.question_id) - order.indexOf(b.question_id));

  return (
    <div className="mx-auto max-w-3xl space-y-4 p-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold">Mistake notebook</h1>
          <p className="text-sm text-slate-600">
            {notebook ? `${notebook.to_review} to review · ${notebook.fixed} fixed` : "Questions you got wrong in quizzes."}
          </p>
        </div>
        <StudentPicker {...students} />
        {topics.length > 1 && (
          <label className="text-sm text-slate-600">Topic
            <select className={field} value={topic} onChange={(event) => setTopic(event.target.value)}>
              <option value="">All topics</option>
              {topics.map((name) => <option key={name} value={name}>{name}</option>)}
            </select>
          </label>
        )}
      </div>
      <ErrorBanner error={error} onRetry={() => void refresh()} />
      {!studentId && <Empty title="No student chosen">Choose a student to see their mistakes.</Empty>}
      {studentId && !notebook && !error && <Spinner label="Loading your mistakes…" />}
      {notebook && notebook.mistakes.length === 0 && (
        <Empty title="No mistakes yet">Questions you get wrong in a quiz are saved here so you can try them again.</Empty>
      )}
      {shown.map((mistake) => (
        <MistakeCard key={mistake.question_id} mistake={mistake} studentId={studentId} onRetried={() => void refresh()} />
      ))}
      {notebook && notebook.mistakes.length > 0 && (
        <p className="text-xs text-slate-400">Trying a question again does not change your mastery score: only quizzes count.</p>
      )}
    </div>
  );
}
