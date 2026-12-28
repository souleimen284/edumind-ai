import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { addDays, dayKey, monday, scoreWord, sevenDays, type DayResult } from "../lib/progress";
import type { ReportQuiz } from "../lib/types";
import { Button } from "./ui";

const LOCALE = "en-GB";
const long = (date: Date) => date.toLocaleDateString(LOCALE, { weekday: "long", day: "numeric", month: "long" });
const short = (date: Date) => date.toLocaleDateString(LOCALE, { day: "numeric", month: "short" });
const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? "" : (word === "quiz" ? "zes" : "s")}`;
const describe = (day: DayResult) => `${Math.round(day.percentage)}%, ${plural(day.quizzes, "quiz")}, ${day.correct} of ${plural(day.questions, "question")} right`;

/** Seven days: one bar for each day with a quiz, and an explicit "No quiz" for the others. */
export function WeekChart({ days, now }: { days: Map<string, DayResult>; now: Date }) {
  const [back, setBack] = useState(0);
  const week = sevenDays(now, back);
  const today = dayKey(now);
  const practised = week.filter((date) => days.has(dayKey(date))).length;
  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <h2 className="mr-auto font-semibold">Day by day</h2>
        <Button variant="ghost" aria-label="Previous 7 days" onClick={() => setBack(back + 1)}>←</Button>
        <span className="min-w-28 text-center text-sm text-slate-600">{back === 0 ? "Last 7 days" : `${short(week[0])} – ${short(week[6])}`}</span>
        <Button variant="ghost" aria-label="Next 7 days" disabled={back === 0} onClick={() => setBack(back - 1)}>→</Button>
      </div>
      <ul className="grid grid-cols-7 gap-1.5" aria-label="Score for each day">
        {week.map((date) => {
          const key = dayKey(date);
          const day = days.get(key);
          const label = `${long(date)}: ${day ? `${describe(day)}. ${scoreWord(day.percentage)}` : "no quiz"}`;
          return (
            <li key={key} aria-label={label} title={label} className="group text-center">
              <div className="flex h-36 flex-col items-center justify-end border-b border-slate-200">
                {day ? (
                  <>
                    <span className="mb-1 text-sm font-semibold text-slate-800">{Math.round(day.percentage)}%</span>
                    <span className="w-6 rounded-t bg-brand-600 group-hover:bg-brand-500" style={{ height: `${Math.max(3, day.percentage)}px` }} />
                  </>
                ) : <span className="mb-2 text-xs leading-tight text-slate-500">No quiz</span>}
              </div>
              <span className={`mt-1.5 inline-block rounded-full px-2 py-0.5 text-xs ${key === today ? "bg-slate-900 font-semibold text-white" : "text-slate-600"}`}>
                {date.toLocaleDateString(LOCALE, { weekday: "short" })}
              </span>
              <span className="mt-0.5 hidden text-xs text-slate-500 sm:block">{day ? scoreWord(day.percentage) : "\u00a0"}</span>
            </li>
          );
        })}
      </ul>
      <p className="mt-3 text-sm text-slate-600">{practised === 0 ? "No quiz in these 7 days." : `You practised on ${practised} of these 7 days.`}</p>
    </div>
  );
}

function useWidth(initial: number) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(initial);
  useEffect(() => {
    if (!box.current || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.max(220, entry.contentRect.width)));
    observer.observe(box.current);
    return () => observer.disconnect();
  }, []);
  return [box, width] as const;
}

const MAX_POINTS = 20;

/** Score of each quiz in the order they were taken, with a crosshair readout. The same values are listed under "Recent quizzes". */
export function ScoreChart({ quizzes }: { quizzes: ReportQuiz[] }) {
  const [box, width] = useWidth(480);
  const [active, setActive] = useState<number | null>(null);
  const points = quizzes.filter((quiz) => quiz.completed_at).slice(-MAX_POINTS);
  const height = 190, left = 40, right = 20, top = 22, bottom = 26;
  const x = (index: number) => points.length === 1 ? (left + width - right) / 2 : left + (index / (points.length - 1)) * (width - left - right);
  const y = (value: number) => top + (1 - value / 100) * (height - top - bottom);
  const line = points.map((quiz, index) => `${index ? "L" : "M"}${x(index).toFixed(1)},${y(quiz.percentage).toFixed(1)}`).join("");
  const last = points.length - 1;
  const shown = active === null ? null : points[Math.min(active, last)];

  const follow = (event: PointerEvent<SVGSVGElement>) => {
    const offset = event.clientX - event.currentTarget.getBoundingClientRect().left;
    setActive(points.reduce((best, _quiz, index) => (Math.abs(x(index) - offset) < Math.abs(x(best) - offset) ? index : best), 0));
  };
  const onKey = (event: KeyboardEvent) => {
    const step = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
    if (!step) return;
    event.preventDefault();
    setActive((current) => Math.min(last, Math.max(0, (current ?? last) + step)));
  };

  return (
    <div>
      <h2 className="font-semibold">Your score, quiz after quiz</h2>
      <p className="mt-1 min-h-10 text-sm text-slate-600" aria-live="polite">
        {shown
          ? <><strong className="text-slate-900">{Math.round(shown.percentage)}%</strong> · {shown.title} · {short(new Date(shown.completed_at!))} · {shown.correct} of {shown.questions} right</>
          : points.length > 1 ? "Point at the line to see each quiz." : "Take another quiz and the line starts to draw your progress."}
      </p>
      <div ref={box}>
        <svg
          width={width} height={height} role="img" tabIndex={0} className="block max-w-full touch-pan-y"
          aria-label={`Quiz scores, oldest first: ${points.map((quiz) => `${Math.round(quiz.percentage)}%`).join(", ")}`}
          onPointerMove={follow} onPointerDown={follow} onPointerLeave={() => setActive(null)} onKeyDown={onKey} onBlur={() => setActive(null)}
        >
          {[0, 50, 100].map((tick) => (
            <g key={tick}>
              <line x1={left} x2={width - right} y1={y(tick)} y2={y(tick)} stroke="#e2e8f0" />
              <text x={left - 8} y={y(tick) + 4} textAnchor="end" fontSize="12" fill="#64748b">{tick}%</text>
            </g>
          ))}
          {points.length > 1 && <path d={`${line}L${x(last)},${y(0)}L${x(0)},${y(0)}Z`} fill="#4f46e5" opacity="0.1" />}
          {active !== null && <line x1={x(active)} x2={x(active)} y1={top} y2={y(0)} stroke="#94a3b8" />}
          <path d={line} fill="none" stroke="#4f46e5" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
          {points.map((quiz, index) => (index === last || index === active || points.length <= 8) && (
            <circle key={quiz.quiz_id} cx={x(index)} cy={y(quiz.percentage)} r={index === active ? 6 : 4.5} fill="#4f46e5" stroke="#fff" strokeWidth="2" />
          ))}
          {active === null && last >= 0 && (
            <text x={Math.min(x(last), width - right)} y={y(points[last].percentage) + (last > 0 && points[last - 1].percentage > points[last].percentage ? 22 : -10)} textAnchor={points.length === 1 ? "middle" : "end"} fontSize="13" fontWeight="600" fill="#0f172a">
              {Math.round(points[last].percentage)}%
            </text>
          )}
          {last >= 0 && <text x={x(0)} y={height - 6} textAnchor={points.length === 1 ? "middle" : "start"} fontSize="12" fill="#64748b">{short(new Date(points[0].completed_at!))}</text>}
          {last > 0 && <text x={x(last)} y={height - 6} textAnchor="end" fontSize="12" fill="#64748b">{short(new Date(points[last].completed_at!))}</text>}
        </svg>
      </div>
    </div>
  );
}

const WEEKS = 12;
/** One hue, light to dark: more questions, darker day. */
const STEPS = [
  { from: 0, color: "bg-slate-100" }, { from: 1, color: "bg-brand-300" }, { from: 5, color: "bg-brand-500" },
  { from: 10, color: "bg-brand-700" }, { from: 20, color: "bg-brand-900" },
];
const step = (questions: number) => STEPS.findLast((item) => questions >= item.from)!.color;

/** Twelve weeks of practice. The colour is how much was done; the score is in the readout. */
export function PracticeCalendar({ days, now }: { days: Map<string, DayResult>; now: Date }) {
  const [active, setActive] = useState<string | null>(null);
  const start = addDays(monday(now), -7 * (WEEKS - 1));
  const today = dayKey(now);
  const cells = Array.from({ length: WEEKS * 7 }, (_, index) => addDays(start, index));
  const inRange = cells.filter((date) => days.has(dayKey(date))).length;
  return (
    <div>
      <h2 className="font-semibold">Practice calendar</h2>
      <p className="mt-1 min-h-10 text-sm text-slate-600" aria-live="polite">{active ?? `${plural(inRange, "day")} of practice in the last ${WEEKS} weeks.`}</p>
      <div className="flex max-w-md gap-2">
        <div className="grid grid-rows-7 gap-1 text-xs text-slate-500" aria-hidden>
          {["Mon", "", "Wed", "", "Fri", "", "Sun"].map((name, index) => <span key={index} className="flex items-center">{name}</span>)}
        </div>
        <ul className="grid flex-1 grid-flow-col grid-rows-7 gap-1" aria-label={`Practice in the last ${WEEKS} weeks`} onPointerLeave={() => setActive(null)}>
          {cells.map((date) => {
            const key = dayKey(date);
            const day = days.get(key);
            if (key > today) return <li key={key} aria-hidden className="h-5" />;
            const label = `${long(date)}: ${day ? describe(day) : "no quiz"}`;
            return (
              <li key={key} className="h-5">
                {/* Only days with practice are keyboard stops: eighty empty ones would be a trap. */}
                <span role="img" aria-label={label} tabIndex={day ? 0 : undefined}
                  className={`block h-full rounded-[4px] hover:ring-2 hover:ring-slate-400 ${step(day?.questions ?? 0)}`}
                  onPointerEnter={() => setActive(label)} onFocus={() => setActive(label)} onBlur={() => setActive(null)} />
              </li>
            );
          })}
        </ul>
      </div>
      <p className="mt-2 flex max-w-md items-center justify-between text-xs text-slate-500">
        <span>From {short(start)}</span>
        <span className="flex items-center gap-1">Fewer questions {STEPS.map((item) => <span key={item.from} aria-hidden className={`h-3 w-3 rounded-[3px] ${item.color}`} />)} More</span>
      </p>
    </div>
  );
}

/** A horizontal score bar, with its value beside it. */
export function ScoreBar({ value, label }: { value: number; label: string }) {
  return (
    <span className="flex items-center gap-2">
      <span className="h-2.5 flex-1 overflow-hidden rounded-r bg-brand-100" role="img" aria-label={label}>
        <span className="block h-full rounded-r bg-brand-600" style={{ width: `${Math.min(100, Math.max(0, value))}%` }} />
      </span>
      <span className="w-11 text-right text-sm font-semibold tabular-nums">{Math.round(value)}%</span>
    </span>
  );
}
