import type {
  GenerateQuizRequest, HistoryResponse, MistakeNotebook, Profile, Quiz, QuizHints, QuizListItem, QuizResult,
  Recommendation, RetryResult, StudentListItem, StudentReport, StudyLesson,
  TutorResponse,
} from "./types";
import { callLog } from "./callLog";

/** "/api" goes through the Vite proxy (no CORS needed). Set VITE_API_BASE_URL to call the backend directly. */
export function apiBase(): string {
  const configured = import.meta.env.VITE_API_BASE_URL as string | undefined;
  return configured ? configured.replace(/\/+$/, "") : "/api";
}

export type ErrorKind = "http" | "network" | "timeout";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly kind: ErrorKind,
    readonly status: number | null = null,
    readonly body: unknown = null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function describeDetail(body: unknown): string | null {
  if (!body || typeof body !== "object" || !("detail" in body)) return null;
  const detail = (body as { detail: unknown }).detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        const entry = item as { loc?: unknown[]; msg?: string };
        return `${(entry.loc ?? []).filter((part) => part !== "body").join(".")}: ${entry.msg ?? "invalid"}`;
      })
      .join("; ");
  }
  return JSON.stringify(detail);
}

interface RequestOptions {
  body?: unknown;
  /** Raw payload (a File) sent as-is, e.g. a PDF upload. */
  rawBody?: Blob;
  query?: Record<string, string | number | undefined | null>;
  timeoutMs?: number;
  /** Read a successful answer another way than JSON (e.g. an image). */
  read?: (response: Response) => Promise<unknown>;
}

const SHORT = 30_000;
const LLM = 150_000;
const QUIZ_GENERATION = 240_000;

export async function request<T>(method: string, path: string, options: RequestOptions = {}): Promise<T> {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(options.query ?? {})) {
    if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
  }
  const queryString = params.toString();
  const url = `${apiBase()}${path}${queryString ? `?${queryString}` : ""}`;
  const controller = new AbortController();
  const timeoutMs = options.timeoutMs ?? SHORT;
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const started = performance.now();
  const record = (status: number | null, response: unknown, error?: string) =>
    callLog.add({
      method, path: `${path}${queryString ? `?${queryString}` : ""}`, status,
      ms: Math.round(performance.now() - started), request: options.rawBody ? "(file upload)" : options.body, response, error,
    });
  try {
    const response = await fetch(url, {
      method,
      headers: options.rawBody
        ? { "Content-Type": "application/pdf" }
        : options.body !== undefined ? { "Content-Type": "application/json; charset=utf-8" } : undefined,
      body: options.rawBody ?? (options.body !== undefined ? JSON.stringify(options.body) : undefined),
      signal: controller.signal,
    });
    if (options.read && response.ok) {
      const value = await options.read(response);
      record(response.status, "(binary)");
      return value as T;
    }
    const text = await response.text();
    let parsed: unknown = null;
    if (text) {
      try {
        parsed = JSON.parse(text);
      } catch {
        parsed = text;
      }
    }
    if (!response.ok) {
      const message = describeDetail(parsed) ?? `The server answered with HTTP ${response.status}`;
      record(response.status, parsed, message);
      throw new ApiError(message, "http", response.status, parsed);
    }
    record(response.status, parsed);
    return parsed as T;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if (controller.signal.aborted) {
      const message = `No answer after ${Math.round(timeoutMs / 1000)} s. The backend may still be working; check the server console.`;
      record(null, null, message);
      throw new ApiError(message, "timeout");
    }
    const message = "Cannot reach the backend. Is `python -m edumind.api` running from the repository folder?";
    record(null, null, message);
    throw new ApiError(message, "network");
  } finally {
    clearTimeout(timer);
  }
}

export interface CourseInfo { course_id: string; chunks: number; files: string[]; pages: number }
export interface IngestJob {
  id: string; course_id: string; filename: string; profile: string;
  status: "queued" | "running" | "done" | "failed"; message: string;
  pages: number; text_pages: number; chunks_added: number;
}

export const api = {
  listCourses: () => request<{ courses: CourseInfo[] }>("GET", "/courses"),
  uploadCourse: (file: File, courseId: string, profile: "default" | "math", append: boolean) =>
    request<IngestJob>("POST", "/courses", {
      rawBody: file, timeoutMs: 300_000,
      query: { course_id: courseId, filename: file.name, chunking_profile: profile, append: append ? "true" : undefined },
    }),
  courseJob: (jobId: string) => request<IngestJob>("GET", `/courses/jobs/${encodeURIComponent(jobId)}`),
  /** Example questions about one course. The first call for a course may ask the language model. */
  suggestions: (courseId: string) =>
    request<{ course_id: string; questions: string[] }>("GET", `/courses/${encodeURIComponent(courseId)}/suggestions`, { timeoutMs: LLM }),
  /** One page of the course PDF, as an image. */
  coursePage: (courseId: string, filename: string, page: number) =>
    request<{ image: Blob; pageCount: number | null }>("GET", `/courses/${encodeURIComponent(courseId)}/pages/${page}`, {
      query: { filename },
      read: async (response) => ({ image: await response.blob(), pageCount: Number(response.headers.get("X-Page-Count")) || null }),
    }),
  createConversation: (courseId: string) =>
    request<{ conversation_id: string; course_id: string }>("POST", "/conversations", {
      body: { course_id: courseId },
    }),
  sendMessage: (conversationId: string, courseId: string, message: string, studentId?: string) =>
    request<TutorResponse>("POST", `/conversations/${encodeURIComponent(conversationId)}/messages`, {
      body: { course_id: courseId, message, ...(studentId ? { student_id: studentId } : {}) },
      timeoutMs: LLM,
    }),
  history: (conversationId: string) =>
    request<HistoryResponse>("GET", `/conversations/${encodeURIComponent(conversationId)}/history`),
  deleteConversation: (conversationId: string) =>
    request<null>("DELETE", `/conversations/${encodeURIComponent(conversationId)}`),
  generateQuiz: (body: GenerateQuizRequest) =>
    request<Quiz>("POST", "/quizzes/generate", { body, timeoutMs: QUIZ_GENERATION }),
  getQuiz: (quizId: string, studentId: string) =>
    request<Quiz>("GET", `/quizzes/${encodeURIComponent(quizId)}`, { query: { student_id: studentId } }),
  /** The next hint for a question (all hints so far are returned). */
  quizHint: (quizId: string, questionId: string, studentId: string) =>
    request<QuizHints>("POST", `/quizzes/${encodeURIComponent(quizId)}/questions/${encodeURIComponent(questionId)}/hint`, {
      body: { student_id: studentId }, timeoutMs: LLM,
    }),
  submitQuiz: (quizId: string, studentId: string, answers: Record<string, string>) =>
    request<QuizResult>("POST", `/quizzes/${encodeURIComponent(quizId)}/submit`, {
      body: { student_id: studentId, answers },
      timeoutMs: LLM,
    }),
  quizResults: (quizId: string, studentId: string) =>
    request<QuizResult>("GET", `/quizzes/${encodeURIComponent(quizId)}/results`, {
      query: { student_id: studentId },
    }),
  listQuizzes: (studentId: string) =>
    request<QuizListItem[]>("GET", "/quizzes", { query: { student_id: studentId } }),
  mistakes: (studentId: string) =>
    request<MistakeNotebook>("GET", `/students/${encodeURIComponent(studentId)}/mistakes`),
  retryMistake: (studentId: string, questionId: string, answer: string) =>
    request<RetryResult>("POST", `/students/${encodeURIComponent(studentId)}/mistakes/${encodeURIComponent(questionId)}/retry`, {
      body: { answer }, timeoutMs: LLM,
    }),
  students: () => request<StudentListItem[]>("GET", "/students"),
  addStudent: (name: string) => request<StudentListItem>("POST", "/students", { body: { name } }),
  /** A lesson on a weak topic. The first call may ask the language model; then it is saved. */
  study: (studentId: string, courseId: string, topic: string) =>
    request<StudyLesson>("POST", `/students/${encodeURIComponent(studentId)}/study`, { body: { course_id: courseId, topic }, timeoutMs: LLM }),
  /** Dated quiz results (all courses, or one) and, for one course, progress through its chapters. */
  report: (studentId: string, courseId?: string) =>
    request<StudentReport>("GET", `/students/${encodeURIComponent(studentId)}/report`, { query: { course_id: courseId } }),
  profile: (studentId: string, courseId?: string) =>
    request<Profile>("GET", `/students/${encodeURIComponent(studentId)}/profile`, {
      query: { course_id: courseId },
    }),
  recommendations: (studentId: string, courseId?: string) =>
    request<Recommendation[]>("GET", `/students/${encodeURIComponent(studentId)}/recommendations`, {
      query: { course_id: courseId },
    }),
  /** Active LLM provider and model (never credentials). */
  guardrailStats: () => request<import("./types").GuardrailStats>("GET", "/system/guardrails"),
  llmInfo: () => request<{ provider: string; model: string }>("GET", "/system/llm"),
  /** FastAPI publishes its own route table; reading it is a real connectivity check. */
  openApi: () =>
    request<{ info?: { title?: string; version?: string }; paths?: Record<string, unknown> }>(
      "GET", "/openapi.json",
    ),
};
