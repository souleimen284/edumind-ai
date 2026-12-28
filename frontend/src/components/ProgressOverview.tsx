import { useEffect, useMemo, useState } from "react";
import { api } from "../lib/api";
import { addDays, average, byDay, dayKey, streak, summary, trend } from "../lib/progress";
import type { GenerateQuizRequest, StudentReport } from "../lib/types";
import { PageLink } from "./PageViewer";
import { PracticeCalendar, ScoreBar, ScoreChart, WeekChart } from "./ProgressCharts";
import { Button, Card, ErrorBanner, Spinner } from "./ui";

/**
 * How the student progresses over time: the week day by day, the score curve, the practice calendar and the chapters.
 * Totals, mastery by topic, recent quizzes and recommendations stay in the Learning page and are not repeated here.
 */
export function ProgressOverview({ student, course, starting, onStartQuiz }: {
  student: string; course?: string; starting: string | null; onStartQuiz: (key: string, request: GenerateQuizRequest) => void;
}) {
  const [report, setReport] = useState<StudentReport | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [attempt, setAttempt] = useState(0);
  const [now] = useState(() => new Date());

  useEffect(() => {
    let current = true; // a slow answer for the previous subject must not replace the new one
    api.report(student, course).then(
      (result) => { if (current) { setReport(result); setError(null); } },
      (e: unknown) => { if (current) { setReport(null); setError(e); } },
    );
    return () => { current = false; };
  }, [student, course, attempt]);

  const quizzes = useMemo(() => report?.quizzes ?? [], [report]);
  const days = useMemo(() => byDay(quizzes), [quizzes]);
  if (error) return <ErrorBanner error={error} onRetry={() => setAttempt((n) => n + 1)} />;
  if (!report) return <Spinner label="Preparing your progress…" />;

  const recent = trend(quizzes, now);
  const lastSeven = Array.from({ length: 7 }, (_, index) => dayKey(addDays(now, -index))).filter((key) => days.has(key)).length;
  const facts = [
    ["Days practised, last 7", `${lastSeven} of 7`], ["Days in a row", String(streak(days, now))],
    ["Mistakes fixed", String(report.reviews.filter((review) => review.fixed).length)],
  ];
  const next = report.next_chapters.map((title) => report.chapters.find((chapter) => chapter.title === title)!);

  const learnNext = course && next.length > 0 && (
    <Card className="bg-brand-50">
      <h2 className="mb-3 font-semibold">{quizzes.length ? "What to learn next" : "Where to start"}</h2>
      <ul className="space-y-5">
        {next.map((chapter) => (
          <li key={chapter.title} className="text-sm">
            <p className="mb-2 font-medium">{chapter.title}</p>
            <p className="flex flex-wrap items-center gap-x-4 gap-y-2">
              <Button disabled={starting !== null} onClick={() => onStartQuiz(chapter.title, {
                student_id: student, course_id: course, topic: chapter.title, question_count: 5, question_types: ["mcq", "true_false"],
              })}>
                {starting === chapter.title ? "Preparing the quiz…" : "Try a first quiz"}
              </Button>
              <PageLink courseId={course} filename={chapter.filename} page={chapter.first_page}>{`Read from page ${chapter.first_page}`}</PageLink>
            </p>
          </li>
        ))}
      </ul>
    </Card>
  );

  return (
    <>
      {quizzes.length > 0 && (
        <>
          <Card className="flex flex-wrap items-center gap-x-10 gap-y-4 !p-6">
            <div>
              <p className="text-sm text-slate-600">{recent.recent !== null ? "Average score, last 7 days" : "Average score so far"}</p>
              <p className="text-6xl font-semibold tracking-tight" data-testid="headline-score">{Math.round(recent.recent ?? average(quizzes) ?? 0)}%</p>
            </div>
            <p className="min-w-56 flex-1 text-lg text-slate-800">{summary(recent)}</p>
            <dl className="flex flex-wrap gap-x-8 gap-y-3 text-sm">
              {facts.map(([label, value]) => (
                <div key={label} className="flex flex-col-reverse"><dt className="text-slate-600">{label}</dt><dd className="text-xl font-semibold">{value}</dd></div>
              ))}
            </dl>
          </Card>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card><WeekChart days={days} now={now} /></Card>
            <Card><ScoreChart quizzes={quizzes} /></Card>
            <Card><PracticeCalendar days={days} now={now} /></Card>
            {learnNext}
          </div>
        </>
      )}
      {quizzes.length === 0 && learnNext}
      {course && report.chapters.length > 0 && (
        <Card>
          <h2 className="font-semibold">Chapters of the book</h2>
          <p className="mt-1 text-sm text-slate-600">
            You have practised {report.chapters.filter((chapter) => chapter.questions > 0).length} of {report.chapters.length} chapters. The bar is your share of right answers.
          </p>
          <ol className="mt-4 grid gap-x-8 gap-y-3 md:grid-cols-2">
            {report.chapters.map((chapter) => (
              <li key={chapter.title}>
                <span className="mb-1 flex justify-between gap-3 text-sm">
                  <span className={chapter.questions ? "font-medium" : "text-slate-600"}>{chapter.title}</span>
                  <span className="shrink-0 text-xs text-slate-500">{chapter.questions ? `${chapter.correct} of ${chapter.questions} right` : "Not started"}</span>
                </span>
                {chapter.questions > 0 && <ScoreBar value={(chapter.correct / chapter.questions) * 100} label={`${chapter.title}: ${chapter.correct} of ${chapter.questions} right`} />}
              </li>
            ))}
          </ol>
        </Card>
      )}
    </>
  );
}
