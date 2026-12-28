import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { Button, ErrorBanner, Spinner } from "./ui";

interface BookPage { courseId: string; filename: string; page: number }

/** Shows the real page of the course PDF, so the student can check a formula or read around a citation. */
function PageViewer({ courseId, filename, page, onClose }: BookPage & { onClose: () => void }) {
  const [current, setCurrent] = useState(page);
  const [attempt, setAttempt] = useState(0);
  const [pageCount, setPageCount] = useState<number | null>(null);
  const [loaded, setLoaded] = useState<{ page: number; url?: string; error?: unknown } | null>(null);
  const closeButton = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    let cancelled = false;
    let url: string | undefined;
    api.coursePage(courseId, filename, current).then(
      (result) => {
        if (cancelled) return;
        url = URL.createObjectURL(result.image);
        setPageCount(result.pageCount);
        setLoaded({ page: current, url });
      },
      (error: unknown) => { if (!cancelled) setLoaded({ page: current, error }); },
    );
    return () => {
      cancelled = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [courseId, filename, current, attempt]);

  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    closeButton.current?.focus();
    return () => opener?.focus?.();
  }, []);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const shown = loaded?.page === current ? loaded : null;
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-slate-900/60 p-3 md:p-6" onClick={onClose}>
      <div
        role="dialog" aria-modal="true" aria-label={`Page ${current} of ${filename}`}
        className="flex h-full w-full max-w-4xl flex-col overflow-hidden rounded-xl bg-white shadow-xl"
        onClick={(event) => event.stopPropagation()}
      >
        <header className="flex flex-wrap items-center gap-2 border-b border-slate-200 px-4 py-2.5">
          <p className="min-w-0 flex-1 truncate text-sm text-slate-500">{filename}</p>
          <Button variant="secondary" aria-label="Previous page" disabled={current <= 1} onClick={() => setCurrent(current - 1)}>←</Button>
          <span className="text-sm font-medium tabular-nums">Page {current}{pageCount ? ` / ${pageCount}` : ""}</span>
          <Button variant="secondary" aria-label="Next page" disabled={pageCount === null || current >= pageCount} onClick={() => setCurrent(current + 1)}>→</Button>
          <button ref={closeButton} className="rounded-lg px-3 py-2 text-sm font-medium text-slate-600 hover:bg-slate-100" onClick={onClose}>Close</button>
        </header>
        <div className="min-h-0 flex-1 overflow-auto bg-slate-100 p-3">
          {!shown && <Spinner label="Opening the page…" />}
          {shown?.error !== undefined && (
            <ErrorBanner error={shown.error} onRetry={() => { setLoaded(null); setAttempt((n) => n + 1); }} />
          )}
          {shown?.url && <img src={shown.url} alt={`Page ${current} of ${filename}`} className="mx-auto w-full max-w-3xl bg-white shadow" />}
        </div>
      </div>
    </div>
  );
}

/** A button that opens the book at one page. */
export function PageLink({ courseId, filename, page, children, className = "" }: BookPage & { children: string; className?: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        type="button"
        className={`text-xs font-medium text-brand-700 underline underline-offset-2 hover:text-brand-600 ${className}`}
        onClick={() => setOpen(true)}
      >
        {children}
      </button>
      {open && <PageViewer courseId={courseId} filename={filename} page={page} onClose={() => setOpen(false)} />}
    </>
  );
}
