import { useEffect, useState } from "react";
import { AppStateProvider, useApp } from "./state/AppState";
import { CoursesPage } from "./pages/Courses";
import { DashboardPage } from "./pages/Dashboard";
import { DevPanel } from "./pages/DevPanel";
import { HistoryPage } from "./pages/History";
import { MistakesPage } from "./pages/Mistakes";
import { QuizPage } from "./pages/Quiz";
import { TutorPage } from "./pages/Tutor";

const TABS = [
  { id: "tutor", label: "AI Tutor" },
  { id: "courses", label: "Courses" },
  { id: "quiz", label: "Quiz Center" },
  { id: "mistakes", label: "Mistakes" },
  { id: "dashboard", label: "Learning" },
  { id: "history", label: "History" },
  { id: "dev", label: "Developer" },
] as const;
type TabId = (typeof TABS)[number]["id"];

function tabFromHash(): TabId {
  const hash = window.location.hash.replace("#", "");
  return (TABS.find((tab) => tab.id === hash)?.id ?? "tutor") as TabId;
}

function Shell() {
  const [tab, setTab] = useState<TabId>(tabFromHash);
  const { updateSettings, newConversation } = useApp();
  const [quizToOpen, setQuizToOpen] = useState<string | null>(null);
  const [question, setQuestion] = useState("");

  useEffect(() => {
    const onHash = () => setTab(tabFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  const go = (next: TabId) => {
    window.history.pushState(null, "", `#${next}`);
    setTab(next);
  };
  /** Opens a new conversation of that course with the question written, for the student to complete or send. */
  const askTutor = (courseId: string, text: string) => {
    updateSettings({ courseId });
    newConversation();
    setQuestion(text);
    go("tutor");
  };

  return (
    <div className="flex h-full flex-col md:flex-row">
      <nav aria-label="Main" className="flex shrink-0 items-center gap-1 overflow-x-auto border-b border-slate-200 bg-white px-3 py-2 md:w-52 md:flex-col md:items-stretch md:border-b-0 md:border-r md:px-3 md:py-4">
        <div className="mr-3 flex items-center gap-2 px-1 md:mb-4 md:mr-0">
          <span className="grid h-8 w-8 place-items-center rounded-lg bg-brand-600 text-sm font-bold text-white" aria-hidden>E</span>
          <span className="whitespace-nowrap font-semibold">EduMind AI</span>
        </div>
        {TABS.map((item) => (
          <button
            key={item.id}
            onClick={() => go(item.id)}
            aria-current={tab === item.id ? "page" : undefined}
            className={`whitespace-nowrap rounded-lg px-3 py-2 text-left text-sm font-medium ${tab === item.id ? "bg-brand-50 text-brand-700" : "text-slate-600 hover:bg-slate-100"}`}
          >
            {item.label}
          </button>
        ))}
      </nav>
      <main className="min-h-0 min-w-0 flex-1 overflow-y-auto">
        {tab === "tutor" && <TutorPage initialDraft={question} onDraftUsed={() => setQuestion("")} />}
        {tab === "courses" && <CoursesPage onUse={() => go("tutor")} />}
        {tab === "quiz" && <QuizPage openId={quizToOpen} onOpened={() => setQuizToOpen(null)} />}
        {tab === "mistakes" && <MistakesPage />}
        {tab === "dashboard" && <DashboardPage onStartQuiz={(id) => { setQuizToOpen(id); go("quiz"); }} onAskTutor={askTutor} />}
        {tab === "history" && <HistoryPage onOpen={() => go("tutor")} />}
        {tab === "dev" && <DevPanel />}
      </main>
    </div>
  );
}

export default function App() {
  return (
    <AppStateProvider>
      <Shell />
    </AppStateProvider>
  );
}
