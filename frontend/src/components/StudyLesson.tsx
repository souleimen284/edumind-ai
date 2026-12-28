import { useEffect, useState, type ReactNode } from "react";
import { api } from "../lib/api";
import type { StudyLesson as Lesson } from "../lib/types";
import { Markdown } from "./Markdown";
import { PageLink } from "./PageViewer";
import { Button, ErrorBanner, Spinner } from "./ui";

function Part({ number, title, children }: { number: number; title: string; children: ReactNode }) {
  return (
    <section className="grid gap-x-4 sm:grid-cols-[2rem_1fr]">
      <span aria-hidden className="mb-2 grid h-8 w-8 place-items-center rounded-full bg-brand-600 text-sm font-semibold text-white">{number}</span>
      <div className="min-w-0">
        <h3 className="mb-3 text-base font-semibold sm:leading-8">{title}</h3>
        {children}
      </div>
    </section>
  );
}

/** The student thinks about each step before seeing it: that is what makes an example teach something. */
function StepByStep({ example }: { example: Lesson["example"] }) {
  const [shown, setShown] = useState(0);
  const total = example.steps.length + 1; // the result is the last thing revealed
  return (
    <div className="rounded-lg border border-slate-200 p-4">
      <div className="font-medium"><Markdown>{example.problem}</Markdown></div>
      <ol className="mt-3 space-y-2" aria-live="polite">
        {example.steps.slice(0, shown).map((step, index) => (
          <li key={index} className="flex gap-3 text-sm"><span className="pt-0.5 font-semibold text-brand-700">{index + 1}</span><div className="min-w-0 flex-1"><Markdown>{step}</Markdown></div></li>
        ))}
      </ol>
      {shown === total && <div className="mt-3 rounded-lg bg-emerald-50 p-3 text-sm font-medium text-emerald-900"><Markdown>{example.result}</Markdown></div>}
      <div className="mt-3 flex flex-wrap items-center gap-3">
        {shown < total ? (
          <Button variant="secondary" onClick={() => setShown(shown + 1)}>
            {shown === 0 ? "Show the first step" : shown === total - 1 ? "Show the result" : "Show the next step"}
          </Button>
        ) : <Button variant="ghost" onClick={() => setShown(0)}>Hide the steps and try alone</Button>}
        {shown === 0 && <span className="text-sm text-slate-600">Think first: how would you start?</span>}
      </div>
    </div>
  );
}

/** Memory cards: answer in your head, turn the card, and the ones you missed come back until you know them all. */
function MemoryCards({ cards }: { cards: Lesson["cards"] }) {
  const [queue, setQueue] = useState(() => cards.map((_, index) => index));
  const [turned, setTurned] = useState(false);
  const known = cards.length - queue.length;
  const answer = (knew: boolean) => {
    setQueue(([first, ...rest]) => (knew ? rest : [...rest, first]));
    setTurned(false);
  };
  if (!queue.length) {
    return (
      <div role="status" className="rounded-lg bg-emerald-50 p-4 text-sm text-emerald-900">
        <p className="font-medium">You know all {cards.length} cards.</p>
        <Button variant="secondary" className="mt-3" onClick={() => setQueue(cards.map((_, index) => index))}>Go through them again</Button>
      </div>
    );
  }
  const card = cards[queue[0]];
  return (
    <div>
      <div className="mb-2 flex items-center gap-3 text-sm text-slate-600">
        <span className="flex gap-1" aria-hidden>{cards.map((_, index) => <span key={index} className={`h-2 w-6 rounded-full ${index < known ? "bg-brand-600" : "bg-slate-200"}`} />)}</span>
        {known} of {cards.length} known
      </div>
      <div className={`grid min-h-32 content-center rounded-xl border p-5 text-center ${turned ? "border-brand-500 bg-brand-50" : "border-slate-300 bg-white"}`} aria-live="polite">
        <Markdown>{turned ? card.back : card.front}</Markdown>
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        {turned ? (
          <><Button onClick={() => answer(true)}>I knew it</Button><Button variant="secondary" onClick={() => answer(false)}>Not yet, show it again later</Button></>
        ) : <Button onClick={() => setTurned(true)}>Turn the card</Button>}
      </div>
    </div>
  );
}

/** A lesson on one weak topic, made from the student's own mistakes and the pages of the book. */
export function StudyLesson({ student, course, topic, onAskTutor, onTest, testing }: {
  student: string; course: string; topic: string; onAskTutor: (question: string) => void; onTest?: () => void; testing: boolean;
}) {
  const [lesson, setLesson] = useState<Lesson | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let current = true;
    api.study(student, course, topic).then(
      (result) => { if (current) setLesson(result); },
      (e: unknown) => { if (current) setError(e); },
    );
    return () => { current = false; };
  }, [student, course, topic, attempt]);

  if (error) return <ErrorBanner error={error} onRetry={() => { setError(null); setAttempt((n) => n + 1); }} />;
  if (!lesson) return <Spinner label="Preparing your lesson from the book and your mistakes…" />;
  const parts: { title: string; body: ReactNode }[] = [
    { title: "Understand", body: (
      <ul className="space-y-4">
        {lesson.key_ideas.map((idea) => (
          <li key={idea.title} className="text-sm">
            <p className="font-medium">{idea.title}</p>
            <Markdown>{idea.text}</Markdown>
            {idea.page && idea.filename && <PageLink courseId={course} filename={idea.filename} page={idea.page}>{`See it in the book, page ${idea.page}`}</PageLink>}
          </li>
        ))}
      </ul>
    ) },
    ...(lesson.corrections.length ? [{ title: "Your mistakes, corrected", body: (
      <ul className="space-y-3">
        {lesson.corrections.map((item, index) => (
          <li key={index} className="grid gap-px overflow-hidden rounded-lg border border-slate-200 bg-slate-200 text-sm md:grid-cols-2">
            <div className="bg-white p-3"><p className="mb-1 text-xs font-semibold text-red-700">✗ What went wrong</p><Markdown>{item.mistake}</Markdown></div>
            <div className="bg-white p-3"><p className="mb-1 text-xs font-semibold text-emerald-700">✓ Think of it like this</p><Markdown>{item.correction}</Markdown></div>
          </li>
        ))}
      </ul>
    ) }] : []),
    { title: "Follow an example", body: <StepByStep example={lesson.example} /> },
    { title: "Check what you remember", body: <MemoryCards cards={lesson.cards} /> },
  ];
  return (
    <div className="space-y-8 rounded-xl border border-brand-100 bg-white p-4 sm:p-6">
      <div className="text-lg text-slate-800"><Markdown>{lesson.goal}</Markdown></div>
      {parts.map((part, index) => <Part key={part.title} number={index + 1} title={part.title}>{part.body}</Part>)}
      <div className="flex flex-wrap items-center gap-3 border-t border-slate-200 pt-4 text-sm">
        <span className="mr-auto text-slate-600">Still not clear? Ask. Feeling ready? Test yourself.</span>
        <Button variant="secondary" onClick={() => onAskTutor(`Explique-moi simplement : ${topic}. Je n'ai pas encore bien compris.`)}>Ask the tutor</Button>
        {onTest && <Button disabled={testing} onClick={onTest}>{testing ? "Preparing the quiz…" : "Test myself"}</Button>}
      </div>
    </div>
  );
}
