import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Markdown } from "../components/Markdown";
import { Sources } from "../components/Sources";
import { Badge, Button, Card, Empty, ErrorBanner, Spinner, field } from "../components/ui";
import { splitAnswerNotes } from "../lib/answerNotes";
import type { GuardrailInfo, HelpLevel } from "../lib/types";
import { useApp, type ChatMessage } from "../state/AppState";

const EXAMPLES = [
  "Qu'est-ce que la dérivée seconde et un point d'inflexion ?",
  "Comment montrer qu'une suite est croissante ?",
  "Comment résoudre une équation du second degré dans C quand le discriminant est négatif ?",
];

const HELP_LABEL: Record<HelpLevel, string> = { 1: "Small hint", 2: "Bigger hint", 3: "Full solution" };

const NOTE_TEXT: Record<string, string> = {
  invalid_citation: "Some page references in this answer could not be matched to the course pages that were retrieved.",
  missing_citation: "This answer does not cite a course page.",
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

function AssistantMessage({ message, courseId, onMoreHelp }: {
  message: ChatMessage; courseId: string; onMoreHelp?: (level: HelpLevel) => void;
}) {
  const { body, notes } = splitAnswerNotes(message.content);
  return (
    <Card className="max-w-3xl">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <Badge tone="indigo">{message.helpLevel ? HELP_LABEL[message.helpLevel] : "Generated explanation"}</Badge>
        {message.personalization?.personalized && (
          <Badge tone="slate">
            Adapted to your level{message.personalization.focus_topic ? ` · ${message.personalization.focus_topic}` : ""}
            {message.personalization.style ? ` · ${message.personalization.style}` : ""}
          </Badge>
        )}
      </div>
      <GuardrailNotice guardrail={message.guardrail} />
      {message.insufficientContext && (
        <div role="note" className="mb-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          <p className="font-medium">Insufficient course context</p>
          <p>The backend did not find enough supporting material in this course to answer reliably. Treat the text below with care.</p>
        </div>
      )}
      <Markdown>{body}</Markdown>
      {onMoreHelp && message.helpLevel && message.helpLevel < 3 && (
        <div className="mt-3 flex flex-wrap gap-2">
          {message.helpLevel === 1 && <Button variant="secondary" onClick={() => onMoreHelp(2)}>Bigger hint</Button>}
          <Button variant="secondary" onClick={() => onMoreHelp(3)}>Show the full solution</Button>
        </div>
      )}
      {notes.length > 0 && (
        <div role="note" className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          <p className="font-medium">Answer check · added by the backend</p>
          <ul className="mt-1 list-disc space-y-1 pl-5">
            {notes.map((note) => <li key={note}>{note.replace(/^note\s*:\s*/i, "")}</li>)}
          </ul>
        </div>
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

export function TutorPage() {
  const app = useApp();
  const [draft, setDraft] = useState("");
  const bottom = useRef<HTMLDivElement>(null);
  const hasMessages = app.messages.length > 0;
  const courseLocked = Boolean(app.active);

  useEffect(() => {
    bottom.current?.scrollIntoView?.({ behavior: "smooth", block: "end" });
  }, [app.messages.length, app.sending]);

  const submit = async (text = draft) => {
    const value = text.trim();
    if (!value || app.sending) return;
    setDraft("");
    await app.send(value, app.settings.hintMode ? 1 : undefined);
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
          <input
            list="course-options"
            aria-label="Course id"
            className={`${field} w-36`}
            value={courseLocked ? app.active!.courseId : app.settings.courseId}
            disabled={courseLocked}
            onChange={(event) => app.updateSettings({ courseId: event.target.value.trim() })}
          />
          <datalist id="course-options">
            {app.settings.recentCourses.map((course) => <option key={course} value={course} />)}
          </datalist>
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
              <p>Answers are grounded in the selected course. Course ids are free text because the backend has no course list.</p>
              <div className="mt-3 flex flex-col items-center gap-2">
                {EXAMPLES.map((example) => (
                  <button
                    key={example}
                    className="max-w-full rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-left text-slate-700 hover:border-brand-500"
                    onClick={() => void submit(example)}
                  >
                    {example}
                  </button>
                ))}
              </div>
            </Empty>
          )}
          {app.messages.map((message) =>
            message.role === "user" ? (
              <div key={message.id} className="flex flex-col items-end gap-1">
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
                key={message.id} message={message} courseId={app.active?.courseId ?? app.settings.courseId}
                onMoreHelp={!app.sending && message.id === app.messages[app.messages.length - 1].id
                  ? (level) => void app.send(level === 2 ? "Bigger hint" : "Show the full solution", level) : undefined}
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
                  onRetry={() => { const { text, helpLevel } = app.startError!; app.dismissStartError(); void app.send(text, helpLevel); }}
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
        <label className="mx-auto mb-2 flex max-w-3xl items-center gap-2 text-sm text-slate-600">
          <input type="checkbox" checked={app.settings.hintMode ?? false} onChange={(event) => app.updateSettings({ hintMode: event.target.checked })} />
          Hint mode: help me find the answer myself
        </label>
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
