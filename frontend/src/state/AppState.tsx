import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from "react";
import { api } from "../lib/api";
import {
  loadConversations, loadSettings, saveConversations, saveSettings,
  type Settings, type StoredConversation,
} from "../lib/storage";
import type { GuardrailInfo, HelpLevel, Personalization, SourceItem } from "../lib/types";

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources?: SourceItem[];
  insufficientContext?: boolean;
  guardrail?: GuardrailInfo | null;
  personalization?: Personalization | null;
  /** On a question: the help asked for (kept for Retry). On an answer: the help given. */
  helpLevel?: HelpLevel;
  /** True when this message came from /history, which stores only role and text. */
  fromHistory?: boolean;
  failed?: string;
}

interface AppState {
  settings: Settings;
  updateSettings: (patch: Partial<Settings>) => void;
  conversations: StoredConversation[];
  activeId: string | null;
  active: StoredConversation | null;
  messages: ChatMessage[];
  sending: boolean;
  loadingHistory: boolean;
  historyError: unknown;
  /** Set when the first message could not even create its conversation (nothing was sent). */
  startError: { text: string; message: string; helpLevel?: HelpLevel } | null;
  dismissStartError: () => void;
  newConversation: () => void;
  openConversation: (id: string) => Promise<void>;
  deleteConversation: (id: string) => Promise<void>;
  send: (text: string, helpLevel?: HelpLevel) => Promise<void>;
  retry: (messageId: string) => Promise<void>;
  /** The last raw tutor response, for the developer panel. */
  lastTutor: { at: string; payload: unknown } | null;
}

const NO_MESSAGES: ChatMessage[] = [];
const Context = createContext<AppState | null>(null);
let counter = 0;
const nextId = () => `m${Date.now()}-${(counter += 1)}`;

export function AppStateProvider({ children }: { children: ReactNode }) {
  const [settings, setSettings] = useState<Settings>(loadSettings);
  const [conversations, setConversations] = useState<StoredConversation[]>(loadConversations);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [byId, setById] = useState<Record<string, ChatMessage[]>>({});
  const [sending, setSending] = useState(false);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [historyError, setHistoryError] = useState<unknown>(null);
  const [startError, setStartError] = useState<AppState["startError"]>(null);
  const [lastTutor, setLastTutor] = useState<AppState["lastTutor"]>(null);
  const inFlight = useRef(false); // a second request must never start while one is running

  const updateSettings = useCallback((patch: Partial<Settings>) => {
    setSettings((current) => {
      const next = { ...current, ...patch };
      saveSettings(next);
      return { ...next, recentCourses: [next.courseId, ...next.recentCourses.filter((c) => c !== next.courseId)].filter(Boolean).slice(0, 8) };
    });
  }, []);

  const persist = useCallback((updater: (items: StoredConversation[]) => StoredConversation[]) => {
    setConversations((items) => {
      const next = updater(items);
      saveConversations(next);
      return next;
    });
  }, []);

  const active = conversations.find((item) => item.id === activeId) ?? null;
  const messages = useMemo(() => (activeId ? byId[activeId] ?? NO_MESSAGES : NO_MESSAGES), [activeId, byId]);

  const newConversation = useCallback(() => {
    setActiveId(null);
    setHistoryError(null);
  }, []);

  const openConversation = useCallback(async (id: string) => {
    setActiveId(id);
    setHistoryError(null);
    if (byId[id]?.length) return; // already in memory: keeps sources from this session
    setLoadingHistory(true);
    try {
      const history = await api.history(id);
      setLastTutor({ at: new Date().toISOString(), payload: history });
      setById((current) => ({
        ...current,
        [id]: history.messages.map((message) => ({
          id: nextId(),
          role: message.role === "human" ? "user" : "assistant",
          content: message.content,
          fromHistory: true,
        })),
      }));
    } catch (error) {
      setHistoryError(error);
    } finally {
      setLoadingHistory(false);
    }
  }, [byId]);

  const deleteConversation = useCallback(async (id: string) => {
    await api.deleteConversation(id);
    persist((items) => items.filter((item) => item.id !== id));
    setById((current) => {
      const rest = { ...current };
      delete rest[id];
      return rest;
    });
    setActiveId((current) => (current === id ? null : current));
  }, [persist]);

  const run = useCallback(async (text: string, helpLevel?: HelpLevel, replaceId?: string) => {
    if (inFlight.current) return;
    inFlight.current = true;
    setSending(true);
    setStartError(null);
    const userMessage: ChatMessage = { id: replaceId ?? nextId(), role: "user", content: text, helpLevel };
    let conversationId = activeId;
    let courseId = active?.courseId ?? settings.courseId;
    try {
      if (!conversationId) {
        const created = await api.createConversation(settings.courseId);
        conversationId = created.conversation_id;
        courseId = created.course_id;
        const now = new Date().toISOString();
        persist((items) => [
          { id: created.conversation_id, courseId: created.course_id, title: text.slice(0, 60), createdAt: now, updatedAt: now },
          ...items,
        ]);
        setActiveId(conversationId);
      }
      const id = conversationId;
      setById((current) => {
        const existing = current[id] ?? [];
        // Retrying replaces the failed message instead of adding a duplicate.
        const kept = replaceId ? existing.filter((m) => m.id !== replaceId) : existing;
        return { ...current, [id]: [...kept, userMessage] };
      });
      const response = await api.sendMessage(id, courseId, text, settings.studentId.trim() || undefined, helpLevel);
      setLastTutor({ at: new Date().toISOString(), payload: response });
      setById((current) => ({
        ...current,
        [id]: [
          ...(current[id] ?? []),
          {
            id: nextId(), role: "assistant", content: response.answer, sources: response.sources,
            insufficientContext: response.insufficient_context, guardrail: response.guardrail ?? null, personalization: response.personalization,
            helpLevel: response.hint?.level,
          },
        ],
      }));
      persist((items) => items.map((item) => (item.id === id ? { ...item, updatedAt: new Date().toISOString() } : item)));
    } catch (error) {
      const failure = error instanceof Error ? error.message : String(error);
      if (!conversationId) {
        setStartError({ text, message: failure, helpLevel });
      } else {
        const id = conversationId;
        setById((current) => ({
          ...current,
          [id]: [...(current[id] ?? []).filter((m) => m.id !== userMessage.id), { ...userMessage, failed: failure }],
        }));
      }
    } finally {
      inFlight.current = false;
      setSending(false);
    }
  }, [active, activeId, persist, settings.courseId, settings.studentId]);

  const send = useCallback((text: string, helpLevel?: HelpLevel) => run(text, helpLevel), [run]);
  const retry = useCallback(async (messageId: string) => {
    const failed = messages.find((m) => m.id === messageId);
    if (failed) await run(failed.content, failed.helpLevel, failed.id);
  }, [messages, run]);

  const value = useMemo<AppState>(() => ({
    settings, updateSettings, conversations, activeId, active, messages, sending, loadingHistory,
    historyError, startError, dismissStartError: () => setStartError(null), newConversation, openConversation,
    deleteConversation, send, retry, lastTutor,
  }), [settings, updateSettings, conversations, activeId, active, messages, sending, loadingHistory,
    historyError, startError, newConversation, openConversation, deleteConversation, send, retry, lastTutor]);

  return <Context.Provider value={value}>{children}</Context.Provider>;
}

export function useApp(): AppState {
  const value = useContext(Context);
  if (!value) throw new Error("useApp must be used inside AppStateProvider");
  return value;
}
