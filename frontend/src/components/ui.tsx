import type { ButtonHTMLAttributes, ReactNode } from "react";
import { ApiError } from "../lib/api";

export function Spinner({ label }: { label?: string }) {
  return (
    <span className="inline-flex items-center gap-2 text-sm text-slate-500" role="status" aria-live="polite">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-slate-300 border-t-brand-600" aria-hidden />
      {label}
    </span>
  );
}

type Variant = "primary" | "secondary" | "danger" | "ghost";
const VARIANTS: Record<Variant, string> = {
  primary: "bg-brand-600 text-white hover:bg-brand-700 disabled:bg-slate-300",
  secondary: "border border-slate-300 bg-white text-slate-700 hover:bg-slate-50 disabled:text-slate-400",
  danger: "border border-red-200 bg-white text-red-700 hover:bg-red-50 disabled:text-slate-400",
  ghost: "text-slate-600 hover:bg-slate-100 disabled:text-slate-400",
};

export function Button({
  variant = "primary", className = "", ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant }) {
  return (
    <button
      {...props}
      className={`inline-flex items-center justify-center gap-2 rounded-lg px-3.5 py-2 text-sm font-medium transition-colors disabled:cursor-not-allowed ${VARIANTS[variant]} ${className}`}
    />
  );
}

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <section className={`rounded-xl border border-slate-200 bg-white p-4 shadow-sm ${className}`}>{children}</section>;
}

export function Badge({ children, tone = "slate" }: { children: ReactNode; tone?: "slate" | "green" | "amber" | "red" | "indigo" }) {
  const tones = {
    slate: "bg-slate-100 text-slate-700", green: "bg-emerald-50 text-emerald-700",
    amber: "bg-amber-50 text-amber-800", red: "bg-red-50 text-red-700", indigo: "bg-brand-50 text-brand-700",
  };
  return <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ${tones[tone]}`}>{children}</span>;
}

/** A plain-language next step for the failures students and developers hit most. */
export function hintFor(message: string): string | null {
  if (/daily quota|per day|tokens per day|TPD|RPD/i.test(message)) {
    return "The language model's daily quota is used up. Wait for it to reset, or switch model/provider in the backend settings (LLM_MODEL / LLM_PROVIDER), then press Retry.";
  }
  if (/HTTP 429|rate limit|quota|RESOURCE_EXHAUSTED/i.test(message)) {
    return "The language model is rate-limiting requests. Wait a few seconds and press Retry.";
  }
  if (/HTTP 40[13]|API key|GROQ_API_KEY|GEMINI_API_KEY/i.test(message)) {
    return "The language model rejected or is missing the API key. Check GROQ_API_KEY (or GEMINI_API_KEY) in the backend environment and restart the backend.";
  }
  if (/HTTP 404|unavailable|model/i.test(message) && /model/i.test(message)) {
    return "The configured model is not available. Check LLM_MODEL in the backend settings and restart the backend.";
  }
  if (/failed validation|invalid quiz|independent solution|not in the retrieved context/i.test(message)) {
    return "The generated quiz failed the automatic quality checks (answers, sources or math). It was not saved. Press Retry to generate a new one.";
  }
  if (/network|could not reach|did not answer in time/i.test(message)) {
    return "The language model service could not be reached. Check the internet connection, then press Retry.";
  }
  return null;
}

export function ErrorBanner({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  if (!error) return null;
  const message = error instanceof Error ? error.message : String(error);
  const status = error instanceof ApiError && error.status ? `HTTP ${error.status} · ` : "";
  const hint = hintFor(message);
  return (
    <div role="alert" className="flex items-start justify-between gap-3 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">
      <div>
        <p className="font-medium">Something went wrong</p>
        <p className="mt-0.5 break-words">{status}{message}</p>
        {hint && <p className="mt-1 break-words text-red-900">{hint}</p>}
      </div>
      {onRetry && <Button variant="danger" onClick={onRetry}>Retry</Button>}
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="rounded-xl border border-dashed border-slate-300 bg-white/60 p-8 text-center">
      <p className="font-medium text-slate-700">{title}</p>
      {children && <div className="mt-1 text-sm text-slate-500">{children}</div>}
    </div>
  );
}

export const field = "w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm shadow-sm placeholder:text-slate-400";
