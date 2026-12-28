import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Markdown } from "../components/Markdown";
import { Sources } from "../components/Sources";
import { Badge, Button, Card, Empty, ErrorBanner, Spinner, field } from "../components/ui";
import { splitAnswerNotes } from "../lib/answerNotes";
import { api } from "../lib/api";
import type { GuardrailInfo } from "../lib/types";
import { useApp, type ChatMessage } from "../state/AppState";

/** Shown only when the backend cannot suggest questions: they fit any course. */
const ANY_COURSE = [
  "Quelles sont les notions les plus importantes de ce cours ?",
  "Quelles définitions dois-je connaître dans ce cours ?",
  "Résume-moi le début de ce cours.",
];

function SuggestedQuestions({ courseId, onAsk }: { courseId: string; onAsk: (question: string) => void }) {
  const [loaded, setLoaded] = useState<{ courseId: string; questions: string[] } | null>(null);
  useEffect(() => {
    let cancelled = false;
    api.suggestions(courseId).then(
      (result) => { if (!cancelled) setLoaded({ courseId, questions: result.questions }); },
      () => { if (!cancelled) setLoaded({ courseId, questions: ANY_COURSE }); }, // optional: never an error for the student
    );
    return () => { cancelled = true; };
  }, [courseId]);
  if (loaded?.courseId !== courseId) return <Spinner label="Preparing questions about this course…" />;
  return (
    <>
      {loaded.questions.map((question) => (
        <button
          key={question}
          className="max-w-full rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-left text-slate-700 hover:border-brand-500"
          onClick={() => onAsk(question)}
        >
          {question}
        </button>
      ))}
    </>
  );
}

const NOTE_TEXT: Record<string, string> = {
  invalid_citation: "Some page references in this answer could not be matched to the course pages that were retrieved.",
  missing_citation: "This answer does not come from a page of your course. Check it with the book or your teacher.",
  unverified_math: "Some formulas come from pages that were not extracted reliably, or could not be checked against the course text. Verify them in the textbook.",
  formula_not_in_context: "Some formulas in this answer do not appear in the retrieved course text. Verify them in the textbook.",
  embedded_instructions: "Some retrieved text looked like instructions and was ignored.",
};

/** Distinct, rule-free messages for each guardrail outcome. Provider failures are not shown here (they are errors). */
export function GuardrailNotice({ guardrail }: { guardrail?: GuardrailInfo | null }) {
  if (!guardrail || guardrail.status === "ok") return null;
  if (guardrail.status === "rejected") {
    return (
      <div role="note" data-testid="guardrail-rejected" className="mb-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
        <p className="font-medium">Message not processed</p>
        <p>This message cannot be answered as written. Ask a question about your course instead.</p>
      </div>
    );
  }
  if (guardrail.status === "failed") {
    return (
      <div role="alert" data-testid="guardrail-failed" className="mb-3 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">
        <p className="font-medium">Answer failed validation</p>
        <p>The reply could not be checked reliably, so it was withheld. This is not a lack of course material: try asking again or rephrase.</p>
      </div>
    );
  }
  const lines = [...new Set([guardrail.category ?? "", ...guardrail.notes])].map((key) => NOTE_TEXT[key]).filter(Boolean);
  if (guardrail.category === "invalid_retrieval" && !lines.length) {
    lines.push("Some retrieved course passages were unusable and were left out.");
  }
  if (!lines.length) return null;
  return (
    <div role="note" data-testid="guardrail-warning" className="mb-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
      <p className="font-medium">Reliability warning</p>
      <ul className="mt-1 list-disc space-y-1 pl-5">{lines.map((line) => <li key={line}>{line}</li>)}</ul>
    </div>
  );
}

/** The notes under the answer already explain formula problems in detail: keep only what they do not say. */
function withoutFormulaWarning(guardrail?: GuardrailInfo | null): GuardrailInfo | null | undefined {
  if (guardrail?.status !== "warning") return guardrail;
  return guardrail.notes.includes("missing_citation") ? { ...guardrail, category: null, notes: ["missing_citation"] } : null;
}

function AssistantMessage({ message, courseId }: { message: ChatMessage; courseId: string }) {
  const { body, notes } = splitAnswerNotes(message.content);
  return (
    <Card className="max-w-3xl">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <Badge tone="indigo">Generated explanation</Badge>
        {message.personalization?.personalized && (
          <Badge tone="slate">
            Adapted to your level{message.personalization.focus_topic ? ` · ${message.personalization.focus_topic}` : ""}
            {message.personalization.style ? ` · ${message.personalization.style}` : ""}
          </Badge>
        )}
      </div>
      <GuardrailNotice guardrail={notes.length > 0 ? withoutFormulaWarning(message.guardrail) : message.guardrail} />
      {message.insufficientContext && (
        <div role="note" className="mb-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          <p className="font-medium">Insufficient course context</p>
          <p>The backend did not find enough supporting material in this course to answer reliably. Treat the text below with care.</p>
        </div>
      )}
      <Markdown>{body}</Markdown>
      {notes.length > 0 && (
        <details role="note" className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
          <summary className="cursor-pointer font-medium">Check the formulas in the book</summary>
          <ul className="mt-1 list-disc space-y-1 pl-5">
            {notes.map((note) => <li key={note}>{note.replace(/^note\s*:\s*/i, "")}</li>)}
          </ul>
        </details>
      )}
      {message.fromHistory ? (
        <p className="mt-3 border-t border-slate-100 pt-2 text-xs text-slate-400">
          Loaded from conversation history: the backend keeps the text only, not the retrieved sources.
        </p>
      ) : (
        <Sources sources={message.sources ?? []} courseId={courseId} />
      )}
      {!message.fromHistory && !(message.sources ?? []).length && !message.guardrail?.status.match(/rejected/) && (
        <p className="mt-3 border-t border-slate-100 pt-2 text-xs text-slate-400">No sources were retrieved for this answer.</p>
      )}
    </Card>
  );
}

export function TutorPage({ initialDraft = "", onDraftUsed }: { initialDraft?: string; onDraftUsed?: () => void }) {
  const app = useApp();
  const [draft, setDraft] = useState(initialDraft);
  const bottom = useRef<HTMLDivElement>(null);
  const lastQuestion = useRef<HTMLDivElement>(null);
  const hasMessages = app.messages.length > 0;
  const lastQuestionId = app.messages.findLast((message) => message.role === "user")?.id;
  const courseId = app.active?.courseId ?? app.settings.courseId;
  const [courses, setCourses] = useState<string[]>([]);
  useEffect(() => {
    let cancelled = false;
    api.listCourses().then(
      (result) => { if (!cancelled) setCourses(result.courses.map((course) => course.course_id)); },
      () => undefined, // the current course stays selected and usable
    );
    return () => { cancelled = true; };
  }, []);
  // A conversation belongs to one course, so choosing another course starts a new conversation.
  const changeCourse = (id: string) => {
    app.updateSettings({ courseId: id });
    app.newConversation();
  };

  useEffect(() => {
    // While waiting, show the end; once answered, show the answer from its beginning, not its last source.
    if (app.sending) bottom.current?.scrollIntoView?.({ behavior: "smooth", block: "end" });
    else lastQuestion.current?.scrollIntoView?.({ behavior: "smooth", block: "start" });
  }, [app.messages.length, app.sending]);

  const submit = async (text = draft) => {
    const value = text.trim();
    if (!value || app.sending) return;
    setDraft("");
    onDraftUsed?.();
    await app.send(value);
  };
  const onKey = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void submit();
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="flex flex-wrap items-center gap-3 border-b border-slate-200 bg-white px-4 py-3">
        <label className="flex items-center gap-2 text-sm text-slate-600">
          Course
          <select className={`${field} w-44`} value={courseId} disabled={app.sending} onChange={(event) => changeCourse(event.target.value)}>
            {[...new Set([courseId, ...courses])].sort().map((course) => <option key={course} value={course}>{course}</option>)}
          </select>
        </label>
        {app.active ? (
          <span className="truncate text-xs text-slate-500">Conversation <code>{app.active.id}</code></span>
        ) : (
          <span className="text-xs text-slate-500">New conversation · created with your first message</span>
        )}
        <Button variant="secondary" className="ml-auto" onClick={app.newConversation} disabled={app.sending}>
          New conversation
        </Button>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-5">
        <div className="mx-auto flex max-w-3xl flex-col gap-4">
          {app.loadingHistory && <Spinner label="Loading conversation…" />}
          <ErrorBanner error={app.historyError} />
          {!hasMessages && !app.loadingHistory && (
            <Empty title="Ask your tutor anything from the course">
              <p>Answers are based on the selected course.</p>
              <div className="mt-3 flex flex-col items-center gap-2">
                <SuggestedQuestions courseId={courseId} onAsk={(question) => void submit(question)} />
              </div>
            </Empty>
          )}
          {app.messages.map((message) =>
            message.role === "user" ? (
              <div key={message.id} ref={message.id === lastQuestionId ? lastQuestion : undefined} className="flex flex-col items-end gap-1">
                <div className="max-w-[85%] whitespace-pre-wrap break-words rounded-2xl rounded-br-sm bg-brand-600 px-4 py-2.5 text-sm text-white">
                  {message.content}
                </div>
                {message.failed && (
                  <div className="w-full max-w-xl">
                    <ErrorBanner error={new Error(message.failed)} onRetry={() => void app.retry(message.id)} />
                  </div>
                )}
              </div>
            ) : (
              <AssistantMessage
                key={message.id} message={message} courseId={courseId}
              />
            ),
          )}
          {app.startError && (
            <div className="flex flex-col items-end gap-1">
              <div className="max-w-[85%] whitespace-pre-wrap break-words rounded-2xl rounded-br-sm bg-brand-600 px-4 py-2.5 text-sm text-white">
                {app.startError.text}
              </div>
              <div className="w-full max-w-xl">
                <ErrorBanner
                  error={new Error(app.startError.message)}
                  onRetry={() => { const text = app.startError!.text; app.dismissStartError(); void app.send(text); }}
                />
              </div>
            </div>
          )}
          {app.sending && <Spinner label="The tutor is searching the course and writing an answer…" />}
          <div ref={bottom} />
        </div>
      </div>

      <form
        className="border-t border-slate-200 bg-white px-4 py-3"
        onSubmit={(event) => { event.preventDefault(); void submit(); }}
      >
        <div className="mx-auto flex max-w-3xl items-end gap-2">
          <textarea
            aria-label="Your question"
            className={`${field} min-h-[2.75rem] resize-none`}
            rows={2}
            placeholder="Pose ta question… (Entrée pour envoyer, Maj+Entrée pour une nouvelle ligne)"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={onKey}
          />
          <Button type="submit" disabled={app.sending || !draft.trim()}>Send</Button>
        </div>
      </form>
    </div>
  );
}
