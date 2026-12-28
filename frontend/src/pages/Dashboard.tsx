import { useCallback, useEffect, useState } from "react";
import { PageLink } from "../components/PageViewer";
import { Badge, Button, Card, Empty, ErrorBanner, Spinner, field } from "../components/ui";
import { api } from "../lib/api";
import type { GenerateQuizRequest, Profile, Recommendation, TopicSummary } from "../lib/types";
import { useApp } from "../state/AppState";

const priorityTone = { high: "red", medium: "amber", low: "green" } as const;

function Sparkline({ points }: { points: number[] }) {
  if (points.length < 2) return <span className="text-xs text-slate-400">1 quiz</span>;
  const width = 90, height = 26;
  const path = points.map((value, index) => `${index === 0 ? "M" : "L"}${(index / (points.length - 1)) * width},${height - (Math.min(100, Math.max(0, value)) / 100) * height}`).join(" ");
  return (
    <svg width={width} height={height} role="img" aria-label={`Quiz scores: ${points.map(Math.round).join(", ")} percent`} className="overflow-visible">
      <path d={path} fill="none" stroke="#4f46e5" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}

function TopicRow({ topic }: { topic: TopicSummary }) {
  return (
    <tr className="border-t border-slate-100 align-top">
      <td className="py-2 pr-3 font-medium">{topic.topic}<div className="text-xs font-normal text-slate-400">{topic.course_id}</div></td>
      <td className="py-2 pr-3 tabular-nums">{Math.round(topic.mastery_score)}%</td>
      <td className="py-2 pr-3"><Badge tone={topic.needs_attention ? "amber" : "slate"}>{topic.mastery_level.replace(/_/g, " ")}</Badge></td>
      <td className="py-2 pr-3 text-xs text-slate-600">{topic.status.replace(/_/g, " ")}{topic.flags.length ? ` · ${topic.flags.join(", ")}` : ""}</td>
      <td className="py-2 pr-3"><Sparkline points={topic.history.map((h) => h.percentage)} /></td>
      <td className="py-2 text-xs text-slate-600">{topic.missed_concepts.length ? topic.missed_concepts.map((m) => `${m.concept} (${m.count})`).join(", ") : "—"}</td>
    </tr>
  );
}

export function DashboardPage({ onStartQuiz }: { onStartQuiz: (quizId: string) => void }) {
  const { settings, updateSettings } = useApp();
  const [scope, setScope] = useState<"all" | "course">("all");
  const [profile, setProfile] = useState<Profile | null>(null);
  const [recommendations, setRecommendations] = useState<Recommendation[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [starting, setStarting] = useState<string | null>(null);
  const [startError, setStartError] = useState<unknown>(null);

  const student = settings.studentId.trim();
  const load = useCallback(async () => {
    if (!student) return;
    setLoading(true); setError(null);
    const course = scope === "course" ? settings.courseId.trim() : undefined;
    try {
      const [p, r] = await Promise.all([api.profile(student, course), api.recommendations(student, course)]);
      setProfile(p); setRecommendations(r);
    } catch (e) {
      setError(e);
    } finally {
      setLoading(false);
    }
  }, [student, scope, settings.courseId]);
  // Fetch on mount and whenever the student or scope changes; the loading flag is intentional.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void load(); }, [load]);

  const startQuiz = async (key: string, request: Record<string, unknown>) => {
    setStarting(key); setStartError(null);
    try {
      const quiz = await api.generateQuiz(request as unknown as GenerateQuizRequest);
      onStartQuiz(quiz.id);
    } catch (e) {
      setStartError(e);
    } finally {
      setStarting(null);
    }
  };

  const empty = profile && profile.totals.questions_answered === 0;
  return (
    <div className="mx-auto max-w-5xl space-y-4 p-4">
      <Card className="flex flex-wrap items-end gap-3">
        <label className="text-sm">Student id
          <input className={`${field} w-48`} value={settings.studentId} onChange={(e) => updateSettings({ studentId: e.target.value })} />
        </label>
        <label className="text-sm">Scope
          <select className={field} value={scope} onChange={(e) => setScope(e.target.value as "all" | "course")}>
            <option value="all">All courses</option><option value="course">Course “{settings.courseId}” only</option>
          </select>
        </label>
        <Button variant="secondary" onClick={() => void load()} disabled={loading}>Refresh</Button>
        {loading && <Spinner label="Loading…" />}
      </Card>
      <ErrorBanner error={error} onRetry={() => void load()} />
      {empty && <Empty title="No learning data yet">Complete a quiz in the Quiz Center: mastery, weak topics and recommendations are computed from your graded answers.</Empty>}
      {profile && !empty && (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            {[
              ["Quizzes completed", profile.totals.quizzes_completed],
              ["Questions answered", profile.totals.questions_answered],
              ["Correct answers", profile.totals.correct_answers],
              ["Overall score", `${profile.totals.overall_percentage}%`],
            ].map(([label, value]) => (
              <Card key={label as string}><p className="text-xs text-slate-500">{label}</p><p className="text-2xl font-semibold tabular-nums">{value}</p></Card>
            ))}
          </div>
          <Card>
            <h2 className="mb-1 font-semibold">Mastery by topic</h2>
            {profile.attention_topics.length > 0 && (
              <p className="mb-2 text-sm text-amber-800">Needs attention: {profile.attention_topics.map((t) => t.topic).join(", ")}</p>
            )}
            <div className="overflow-x-auto">
              <table className="w-full min-w-[40rem] text-left text-sm">
                <thead><tr className="text-xs text-slate-500"><th className="pb-1 font-medium">Topic</th><th className="pb-1 font-medium">Mastery</th><th className="pb-1 font-medium">Level</th><th className="pb-1 font-medium">Status</th><th className="pb-1 font-medium">Trend</th><th className="pb-1 font-medium">Missed concepts</th></tr></thead>
                <tbody>{profile.topics.map((topic) => <TopicRow key={`${topic.course_id}-${topic.topic}`} topic={topic} />)}</tbody>
              </table>
            </div>
          </Card>
          <Card>
            <h2 className="mb-2 font-semibold">Recent quizzes</h2>
            <ul className="divide-y divide-slate-100 text-sm">
              {profile.quiz_history.slice(0, 10).map((quiz) => (
                <li key={quiz.quiz_id} className="flex items-center justify-between gap-3 py-1.5">
                  <span className="min-w-0 truncate">{quiz.title} <span className="text-xs text-slate-400">{quiz.course_id}{quiz.completed_at ? ` · ${new Date(quiz.completed_at).toLocaleDateString()}` : ""}</span></span>
                  <span className="tabular-nums">{quiz.percentage}%</span>
                </li>
              ))}
            </ul>
          </Card>
        </>
      )}
      {recommendations && recommendations.length > 0 && (
        <Card>
          <h2 className="mb-2 font-semibold">Recommendations</h2>
          <ErrorBanner error={startError} />
          <ul className="space-y-3">
            {recommendations.map((item, index) => {
              const quizAction = item.actions.find((a) => a.type === "generate_quiz" && a.request);
              const key = `${item.course_id}-${item.topic}-${index}`;
              return (
                <li key={key} className="rounded-lg border border-slate-200 p-3 text-sm">
                  <div className="mb-1 flex flex-wrap items-center gap-2">
                    <Badge tone={priorityTone[item.priority as keyof typeof priorityTone] ?? "slate"}>{item.priority} priority</Badge>
                    <span className="font-medium">{item.topic}</span>
                    {item.suggested_difficulty && <Badge>suggested: {item.suggested_difficulty}</Badge>}
                  </div>
                  <p>{item.recommendation}</p>
                  <p className="mt-1 text-xs text-slate-500">{item.reason}</p>
                  {item.sources.length > 0 && (
                    <p className="mt-1 text-xs text-slate-500">Course pages:{" "}
                      {item.sources.map((s, i) => s.page_number && s.filename ? (
                        <PageLink key={i} className="mr-2" courseId={item.course_id} filename={s.filename} page={s.page_number}>{String(s.page_number)}</PageLink>
                      ) : null)}</p>
                  )}
                  {quizAction?.request && (
                    <Button variant="secondary" className="mt-2" disabled={starting !== null} onClick={() => void startQuiz(key, quizAction.request!)}>
                      {starting === key ? "Generating…" : "Start the suggested quiz"}
                    </Button>
                  )}
                </li>
              );
            })}
          </ul>
        </Card>
      )}
    </div>
  );
}
