import type { ReportQuiz } from "./types";

/** Pure date and score maths for the progress page. Days are the student's own local days. */
export interface DayResult { key: string; quizzes: number; questions: number; correct: number; percentage: number }

export function dayKey(date: Date): string {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

/** Calendar arithmetic through the Date constructor, so that a 23- or 25-hour day never shifts the result. */
export function addDays(date: Date, days: number): Date {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate() + days);
}

export function monday(date: Date): Date {
  return addDays(date, -((date.getDay() + 6) % 7));
}

/** Average score, where every question counts the same: a 10-question quiz weighs more than a 2-question one. */
export function average(quizzes: Pick<ReportQuiz, "percentage" | "questions">[]): number | null {
  const questions = quizzes.reduce((sum, quiz) => sum + quiz.questions, 0);
  return questions ? quizzes.reduce((sum, quiz) => sum + quiz.percentage * quiz.questions, 0) / questions : null;
}

export function byDay(quizzes: ReportQuiz[]): Map<string, DayResult> {
  const groups = new Map<string, ReportQuiz[]>();
  for (const quiz of quizzes) {
    if (!quiz.completed_at) continue;
    const key = dayKey(new Date(quiz.completed_at));
    groups.set(key, [...(groups.get(key) ?? []), quiz]);
  }
  return new Map([...groups].map(([key, items]) => [key, {
    key, quizzes: items.length,
    questions: items.reduce((sum, quiz) => sum + quiz.questions, 0),
    correct: items.reduce((sum, quiz) => sum + quiz.correct, 0),
    percentage: average(items) ?? 0,
  }]));
}

/** Seven days ending today (or 7, 14... days earlier): a calendar week would be almost empty every Monday. */
export function sevenDays(now: Date, weeksBack = 0): Date[] {
  const start = addDays(now, -6 - 7 * weeksBack);
  return Array.from({ length: 7 }, (_, index) => addDays(start, index));
}

/** Days in a row with a quiz, ending today; a streak is still alive if today's quiz has not been done yet. */
export function streak(days: Map<string, DayResult>, now: Date): number {
  let day = days.has(dayKey(now)) ? now : addDays(now, -1);
  let count = 0;
  while (days.has(dayKey(day))) { count += 1; day = addDays(day, -1); }
  return count;
}

export interface Trend { recent: number | null; earlier: number | null; change: number | null }

/** The last seven days against everything before them. */
export function trend(quizzes: ReportQuiz[], now: Date): Trend {
  const since = dayKey(addDays(now, -6));
  const dated = quizzes.filter((quiz) => quiz.completed_at);
  const isRecent = (quiz: ReportQuiz) => dayKey(new Date(quiz.completed_at!)) >= since;
  const recent = average(dated.filter(isRecent));
  const earlier = average(dated.filter((quiz) => !isRecent(quiz)));
  return { recent, earlier, change: recent !== null && earlier !== null ? Math.round(recent) - Math.round(earlier) : null };
}

/** One honest sentence about the week, for the top of the page. */
export function summary({ recent, earlier, change }: Trend): string {
  if (recent === null) return earlier === null ? "Take a first quiz and your progress starts here." : "No quiz in the last 7 days. A short one today gets you going again.";
  if (change === null) return "These are your first results. Come back tomorrow to see how you progress.";
  if (change >= 5) return `You are improving: ${change} points better than before.`;
  if (change <= -5) return `${-change} points lower than before. Look at the topics to work on below.`;
  return "You are holding steady compared with before.";
}

export function scoreWord(percentage: number): "Very good" | "Good" | "Fair" | "Needs work" {
  return percentage >= 85 ? "Very good" : percentage >= 70 ? "Good" : percentage >= 50 ? "Fair" : "Needs work";
}
