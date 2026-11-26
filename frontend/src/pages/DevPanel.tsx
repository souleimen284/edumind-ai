import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, ErrorBanner, Spinner } from "../components/ui";
import { api, apiBase } from "../lib/api";
import { splitAnswerNotes } from "../lib/answerNotes";
import { callLog, useCallLog } from "../lib/callLog";
import type { GuardrailStats, TutorResponse } from "../lib/types";
import { useApp } from "../state/AppState";

function Json({ value }: { value: unknown }) {
  return (
    <pre className="max-h-96 overflow-auto rounded-lg bg-slate-900 p-3 text-xs leading-relaxed text-slate-100">
      {value === undefined ? "—" : JSON.stringify(value, null, 2)}
    </pre>
  );
}

export function DevPanel() {
  const app = useApp();
  const calls = useCallLog();
  const [status, setStatus] = useState<{ ok: boolean; title?: string; version?: string; routes?: string[]; ms?: number } | null>(null);
  const [llm, setLlm] = useState<{ provider: string; model: string } | null>(null);
  const [guards, setGuards] = useState<GuardrailStats | null>(null);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [selected, setSelected] = useState<number | null>(null);

  const check = useCallback(async () => {
    setChecking(true); setError(null);
    const started = performance.now();
    try {
      const doc = await api.openApi();
      setStatus({ ok: true, title: doc.info?.title, version: doc.info?.version, routes: Object.keys(doc.paths ?? {}), ms: Math.round(performance.now() - started) });
      try { setLlm(await api.llmInfo()); } catch { setLlm(null); } // older backends have no such route
      try { setGuards(await api.guardrailStats()); } catch { setGuards(null); }
    } catch (e) {
      setStatus({ ok: false }); setError(e);
    } finally {
      setChecking(false);
    }
  }, []);
  // Check the connection when the panel opens.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void check(); }, [check]);

  const payload = app.lastTutor?.payload as Partial<TutorResponse> | undefined;
  const notes = payload?.answer ? splitAnswerNotes(payload.answer).notes : [];
  const lastQuiz = calls.find((c) => c.path.startsWith("/quizzes/generate") && c.status === 200)?.response as { math_validation?: unknown } | undefined;
  const picked = calls.find((c) => c.id === selected);

  return (
    <div className="mx-auto max-w-5xl space-y-4 p-4">
      <Card>
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="font-semibold">API connection</h2>
          {checking ? <Spinner label="Checking…" /> : status && <Badge tone={status.ok ? "green" : "red"}>{status.ok ? "Reachable" : "Unreachable"}</Badge>}
          <Button variant="secondary" onClick={() => void check()} disabled={checking}>Re-check</Button>
        </div>
        <dl className="mt-3 grid gap-x-6 gap-y-1 text-sm sm:grid-cols-2">
          <div><dt className="inline text-slate-500">Base URL: </dt><dd className="inline"><code>{apiBase()}</code></dd></div>
          <div><dt className="inline text-slate-500">Check: </dt><dd className="inline">GET /openapi.json{status?.ms !== undefined ? ` · ${status.ms} ms` : ""}</dd></div>
          {status?.title && <div><dt className="inline text-slate-500">Service: </dt><dd className="inline">{status.title}{status.version ? ` v${status.version}` : ""}</dd></div>}
          {llm && <div><dt className="inline text-slate-500">LLM: </dt><dd className="inline"><code>{llm.provider}</code> · <code>{llm.model}</code></dd></div>}
          {status?.routes && <div><dt className="inline text-slate-500">Routes published: </dt><dd className="inline">{status.routes.length}</dd></div>}
        </dl>
        <p className="mt-2 text-xs text-slate-400">The backend has no dedicated health endpoint; its published API description is used as the reachability check.</p>
        <div className="mt-2"><ErrorBanner error={error} /></div>
      </Card>

      <Card>
        <h2 className="mb-2 font-semibold">Current session</h2>
        <dl className="grid gap-x-6 gap-y-1 text-sm sm:grid-cols-2">
          <div><dt className="inline text-slate-500">Course: </dt><dd className="inline"><code>{app.active?.courseId ?? app.settings.courseId}</code></dd></div>
          <div><dt className="inline text-slate-500">Student: </dt><dd className="inline"><code>{app.settings.studentId || "—"}</code></dd></div>
          <div className="sm:col-span-2"><dt className="inline text-slate-500">Conversation id: </dt><dd className="inline"><code>{app.activeId ?? "none yet"}</code></dd></div>
        </dl>
      </Card>

      <Card>
        <h2 className="mb-2 font-semibold">Last tutor response</h2>
        {!app.lastTutor ? <p className="text-sm text-slate-500">Nothing yet. Ask the tutor a question.</p> : (
          <div className="space-y-2 text-sm">
            <p className="text-xs text-slate-500">Received {new Date(app.lastTutor.at).toLocaleTimeString()}</p>
            <div className="flex flex-wrap gap-2">
              <Badge tone={payload?.insufficient_context ? "amber" : "green"}>insufficient_context: {String(payload?.insufficient_context ?? "n/a")}</Badge>
              <Badge>{payload?.sources?.length ?? 0} source(s)</Badge>
              <Badge>pages: {(payload?.sources ?? []).map((s) => s.page_number).join(", ") || "—"}</Badge>
              <Badge>{payload?.personalization ? "personalized" : "not personalized"}</Badge>
            </div>
            {notes.length > 0 && (
              <div className="rounded-lg border border-amber-200 bg-amber-50 p-2 text-amber-900">
                <p className="font-medium">Answer-check notes parsed from the answer text</p>
                <ul className="list-disc pl-5">{notes.map((n) => <li key={n}>{n}</li>)}</ul>
              </div>
            )}
            <p className="text-xs text-slate-500">
              Retrieval metadata (scores, ranks, chunk types, per-page reliability) is not part of the API response, so none is shown.
              The sources array above is everything the backend returns about retrieval.
            </p>
            <Json value={app.lastTutor.payload} />
          </div>
        )}
      </Card>

      <Card>
        <h2 className="mb-2 font-semibold">Guardrails</h2>
        <div className="flex flex-wrap gap-2 text-sm">
          <Badge tone={payload?.guardrail?.status === "ok" || !payload?.guardrail ? "green" : "amber"}>last reply: {payload?.guardrail?.status ?? "n/a"}</Badge>
          {payload?.guardrail?.category && <Badge tone="amber">category: {payload.guardrail.category}</Badge>}
          <Badge>retries: {payload?.guardrail?.retries ?? 0}</Badge>
        </div>
        {guards ? (
          <div className="mt-3 text-sm">
            <p className="text-xs text-slate-500">Counters since backend start (metadata only, no message text).</p>
            <ul className="mt-1 grid gap-x-6 sm:grid-cols-2">
              {Object.entries(guards.guards).map(([name, g]) => (
                <li key={name}><code>{name}</code>: {g.checks} checks · avg {g.latency_ms_avg} ms · {Object.entries(g.actions).map(([a, n]) => `${a} ${n}`).join(", ")}</li>
              ))}
              <li>retries: {guards.retries}</li>
            </ul>
            {Object.keys(guards.categories).length > 0 && <p className="mt-1">Categories: {Object.entries(guards.categories).map(([c, n]) => `${c} ${n}`).join(", ")}</p>}
            {Object.keys(guards.failure_stages).length > 0 && <p>Failure stages: {Object.entries(guards.failure_stages).map(([c, n]) => `${c} ${n}`).join(", ")}</p>}
          </div>
        ) : <p className="mt-2 text-sm text-slate-500">Statistics unavailable (older backend).</p>}
      </Card>

      <Card>
        <h2 className="mb-2 font-semibold">Last generated quiz · validation</h2>
        {lastQuiz ? <Json value={lastQuiz.math_validation ?? "No math_validation in this response (non-math course)"} /> : <p className="text-sm text-slate-500">No quiz generated in this session.</p>}
      </Card>

      <Card>
        <div className="mb-2 flex items-center justify-between">
          <h2 className="font-semibold">API calls · {calls.length}</h2>
          <Button variant="ghost" onClick={() => { setSelected(null); callLog.clear(); }}>Clear</Button>
        </div>
        {calls.length === 0 ? <p className="text-sm text-slate-500">No calls recorded yet.</p> : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[32rem] text-left text-xs">
              <thead className="text-slate-500"><tr><th className="pb-1 font-medium">Time</th><th className="pb-1 font-medium">Request</th><th className="pb-1 font-medium">Status</th><th className="pb-1 font-medium">Duration</th><th /></tr></thead>
              <tbody>
                {calls.map((call) => (
                  <tr key={call.id} className="border-t border-slate-100">
                    <td className="py-1 pr-2 tabular-nums">{new Date(call.at).toLocaleTimeString()}</td>
                    <td className="py-1 pr-2"><code>{call.method} {call.path}</code></td>
                    <td className="py-1 pr-2"><Badge tone={call.status && call.status < 400 ? "green" : "red"}>{call.status ?? "no response"}</Badge></td>
                    <td className="py-1 pr-2 tabular-nums">{call.ms} ms</td>
                    <td className="py-1"><Button variant="ghost" onClick={() => setSelected(call.id === selected ? null : call.id)}>{call.id === selected ? "Hide" : "Inspect"}</Button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {picked && (
          <div className="mt-3 space-y-2">
            {picked.error && <p className="text-sm text-red-700">{picked.error}</p>}
            <p className="text-xs font-medium text-slate-500">Request body</p><Json value={picked.request ?? "none"} />
            <p className="text-xs font-medium text-slate-500">Response</p><Json value={picked.response ?? "none"} />
          </div>
        )}
        <p className="mt-2 text-xs text-slate-400">
          Payloads are shown as sent and received. The browser never holds an API key: the Gemini key stays in the backend environment.
        </p>
      </Card>
    </div>
  );
}
