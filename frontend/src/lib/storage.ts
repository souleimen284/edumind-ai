// Small, honest local persistence. The backend has no "list conversations" or "list courses"
// endpoint, so the browser remembers the conversation ids it created and the course ids used.

export interface Settings {
  studentId: string;
  courseId: string;
  recentCourses: string[];
  /** Tutor gives hints step by step instead of a direct answer. */
  hintMode?: boolean;
}

export interface StoredConversation {
  id: string;
  courseId: string;
  title: string;
  createdAt: string;
  updatedAt: string;
}

const SETTINGS_KEY = "edumind.settings.v1";
const CONVERSATIONS_KEY = "edumind.conversations.v1";
export const DEFAULT_SETTINGS: Settings = { studentId: "student-1", courseId: "math", recentCourses: ["math"] };

function read<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key);
    return raw ? ({ ...fallback, ...JSON.parse(raw) } as T) : fallback;
  } catch {
    return fallback;
  }
}

function write(key: string, value: unknown): void {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* storage unavailable (private mode, quota): the app still works without persistence */
  }
}

export const loadSettings = (): Settings => read(SETTINGS_KEY, DEFAULT_SETTINGS);

export function saveSettings(settings: Settings): void {
  const recent = [settings.courseId, ...settings.recentCourses.filter((c) => c !== settings.courseId)];
  write(SETTINGS_KEY, { ...settings, recentCourses: recent.filter(Boolean).slice(0, 8) });
}

export function loadConversations(): StoredConversation[] {
  try {
    const raw = localStorage.getItem(CONVERSATIONS_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

export function saveConversations(items: StoredConversation[]): void {
  write(CONVERSATIONS_KEY, items.slice(0, 100));
}
