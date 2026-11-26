import { useCallback, useEffect, useRef, useState } from "react";
import { Badge, Button, Card, Empty, ErrorBanner, Spinner, field } from "../components/ui";
import { api, type CourseInfo, type IngestJob } from "../lib/api";
import { useApp } from "../state/AppState";

const COURSE_ID = /^[A-Za-z0-9][A-Za-z0-9_-]{0,49}$/;
const MAX_MB = 100;
const POLL_MS = 1500;
const FIRST_POLL_MS = 300;

export function CoursesPage({ onUse }: { onUse: () => void }) {
  const app = useApp();
  const [courses, setCourses] = useState<CourseInfo[] | null>(null);
  const [listError, setListError] = useState<unknown>(null);
  const [courseId, setCourseId] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [profile, setProfile] = useState<"default" | "math">("default");
  const [append, setAppend] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<unknown>(null);
  const [job, setJob] = useState<IngestJob | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const input = useRef<HTMLInputElement>(null);

  const refresh = useCallback(async () => {
    setListError(null);
    try { setCourses((await api.listCourses()).courses); } catch (e) { setListError(e); setCourses([]); }
  }, []);
  // Load the list when the page opens.
  useEffect(() => { void refresh(); return () => { if (timer.current) clearTimeout(timer.current); }; }, [refresh]);

  const idProblem = courseId && !COURSE_ID.test(courseId)
    ? "Use 1–50 letters, digits, '-' or '_' (no spaces), starting with a letter or digit." : null;
  const fileProblem = file && !file.name.toLowerCase().endsWith(".pdf") ? "Choose a PDF file."
    : file && file.size > MAX_MB * 1024 * 1024 ? `This file is larger than ${MAX_MB} MB.` : null;
  const exists = !!courses?.some((c) => c.course_id === courseId);
  const busy = uploading || job?.status === "queued" || job?.status === "running";
  const canSubmit = !!file && COURSE_ID.test(courseId) && !fileProblem && !busy && (!exists || append);

  const poll = useCallback(function run(jobId: string, delay = POLL_MS) {
    timer.current = setTimeout(async () => {
      try {
        const next = await api.courseJob(jobId);
        setJob(next);
        if (next.status === "done") { void refresh(); return; }
        if (next.status === "failed") return;
      } catch (e) {
        setUploadError(e); return;
      }
      run(jobId);
    }, delay);
  }, [refresh]);

  const submit = async () => {
    if (!file || !canSubmit) return;
    setUploading(true); setUploadError(null); setJob(null);
    try {
      const started = await api.uploadCourse(file, courseId, profile, append);
      setJob(started);
      poll(started.id, FIRST_POLL_MS);
    } catch (e) {
      setUploadError(e);
    } finally {
      setUploading(false);
    }
  };

  const reset = () => {
    setFile(null); setCourseId(""); setJob(null); setAppend(false); setUploadError(null);
    if (input.current) input.current.value = "";
  };
  const openCourse = (id: string) => { app.updateSettings({ courseId: id }); onUse(); };

  return (
    <div className="mx-auto max-w-4xl space-y-4 p-4">
      <Card>
        <h2 className="font-semibold">Add a course</h2>
        <p className="mt-1 text-sm text-slate-500">
          Upload a PDF with selectable text. It is split into passages and indexed so the tutor and quizzes can use it.
          Scanned PDFs are not supported (no OCR).
        </p>
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <label className="text-sm text-slate-600">
            Course id
            <input className={`${field} mt-1`} value={courseId} placeholder="e.g. physique" maxLength={50}
              onChange={(e) => setCourseId(e.target.value.trim())} disabled={busy} />
            {idProblem && <span role="alert" className="mt-1 block text-xs text-red-700">{idProblem}</span>}
          </label>
          <label className="text-sm text-slate-600">
            PDF file
            <input ref={input} type="file" accept="application/pdf,.pdf" className={`${field} mt-1`} disabled={busy}
              onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
            {fileProblem && <span role="alert" className="mt-1 block text-xs text-red-700">{fileProblem}</span>}
          </label>
          <label className="text-sm text-slate-600">
            Indexing mode
            <select className={`${field} mt-1`} value={profile} disabled={busy}
              onChange={(e) => setProfile(e.target.value as "default" | "math")}>
              <option value="default">Standard text (any subject)</option>
              <option value="math">Maths book (formula-aware, slower)</option>
            </select>
          </label>
          {exists && (
            <label className="flex items-start gap-2 self-end text-sm text-amber-800">
              <input type="checkbox" className="mt-1" checked={append} onChange={(e) => setAppend(e.target.checked)} disabled={busy} />
              <span>Course “{courseId}” already exists. Add this PDF to it (otherwise pick another id).</span>
            </label>
          )}
        </div>
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <Button onClick={() => void submit()} disabled={!canSubmit}>
            {uploading ? "Uploading…" : "Upload and index"}
          </Button>
          {busy && <Spinner label={job ? job.message : "Uploading the PDF…"} />}
        </div>
        {uploadError != null && <div className="mt-3"><ErrorBanner error={uploadError} /></div>}
        {job?.status === "failed" && (
          <div role="alert" className="mt-3 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">
            <p className="font-medium">Indexing failed</p>
            <p className="mt-0.5 break-words">{job.message}</p>
          </div>
        )}
        {job?.status === "done" && (
          <div role="status" className="mt-3 flex flex-wrap items-center gap-3 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-900">
            <span>
              <strong>{job.course_id}</strong>: {job.message} ({job.text_pages}/{job.pages} pages with text)
            </span>
            <Button variant="secondary" onClick={() => openCourse(job.course_id)}>Open in AI Tutor</Button>
            <Button variant="ghost" onClick={reset}>Add another</Button>
          </div>
        )}
      </Card>

      <Card>
        <div className="flex items-center gap-3">
          <h2 className="font-semibold">Your courses</h2>
          <Button variant="secondary" onClick={() => void refresh()}>Refresh</Button>
        </div>
        {listError != null && <div className="mt-3"><ErrorBanner error={listError} onRetry={() => void refresh()} /></div>}
        {courses === null ? <div className="mt-3"><Spinner label="Loading courses…" /></div>
          : courses.length === 0 ? <div className="mt-3"><Empty title="No course yet">Upload a PDF above to create one.</Empty></div>
          : (
            <ul className="mt-3 divide-y divide-slate-100">
              {courses.map((course) => (
                <li key={course.course_id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                  <div>
                    <p className="font-medium">{course.course_id}</p>
                    <p className="text-xs text-slate-500">
                      {course.files.join(", ")} · {course.pages} pages · {course.chunks} passages
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    {app.settings.courseId === course.course_id && <Badge tone="indigo">selected</Badge>}
                    <Button variant="secondary" onClick={() => openCourse(course.course_id)}>Use in tutor</Button>
                  </div>
                </li>
              ))}
            </ul>
          )}
      </Card>
    </div>
  );
}
