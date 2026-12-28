import { useCallback, useEffect, useId, useRef, useState } from "react";
import { api } from "../lib/api";
import type { StudentListItem } from "../lib/types";
import { useApp } from "../state/AppState";
import { Button, ErrorBanner, field } from "./ui";

const plain = (text: string) => text.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();

/** The students of the backend, and the name to show for an id. */
export function useStudents() {
  const [students, setStudents] = useState<StudentListItem[] | null>(null);
  const reload = useCallback(() => {
    api.students().then(setStudents, () => undefined); // without the list, the current student is still usable
  }, []);
  useEffect(reload, [reload]);
  const nameOf = useCallback((id: string) => students?.find((student) => student.student_id === id)?.name ?? id, [students]);
  return { students, reload, nameOf };
}

/** Choose the current student by name from a searchable list, or add a new one. Nobody has to remember an id. */
export function StudentPicker({ students, reload, nameOf, disabled = false }: ReturnType<typeof useStudents> & { disabled?: boolean }) {
  const { settings, updateSettings } = useApp();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [newName, setNewName] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const box = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const labelId = useId();
  const current = settings.studentId.trim();

  const close = (focus = true) => {
    setOpen(false); setQuery(""); setNewName(null); setError(null);
    if (focus) trigger.current?.focus();
  };
  useEffect(() => {
    if (!open) return;
    const outside = (event: PointerEvent) => { if (!box.current?.contains(event.target as Node)) close(false); };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);

  const choose = (id: string) => { updateSettings({ studentId: id }); close(); };
  const add = async () => {
    setSaving(true); setError(null);
    try {
      const student = await api.addStudent(newName ?? "");
      reload();
      choose(student.student_id);
    } catch (e) {
      setError(e);
    } finally {
      setSaving(false);
    }
  };
  const found = (students ?? []).filter((student) => plain(`${student.name} ${student.student_id}`).includes(plain(query.trim())));

  return (
    <div ref={box} className="relative text-sm" onKeyDown={(event) => { if (event.key === "Escape" && open) { event.stopPropagation(); close(); } }}>
      <span id={labelId}>Student</span>
      <button
        ref={trigger} type="button" disabled={disabled} aria-haspopup="dialog" aria-expanded={open} aria-labelledby={`${labelId} ${labelId}-name`}
        className={`${field} flex min-w-52 items-center justify-between gap-3 text-left disabled:text-slate-400`}
        onClick={() => { if (open) close(); else { setOpen(true); reload(); } }}
      >
        <span id={`${labelId}-name`} className="truncate">{current ? nameOf(current) : "Choose a student"}</span>
        <span aria-hidden className="text-slate-500">▾</span>
      </button>
      {open && (
        <div role="dialog" aria-label="Choose a student" className="absolute left-0 z-20 mt-1 w-72 max-w-[calc(100vw-3rem)] rounded-xl border border-slate-200 bg-white p-2 shadow-lg">
          {newName === null ? (
            <>
              <input
                autoFocus aria-label="Search a student" placeholder="Search by name" className={field} value={query}
                onChange={(event) => setQuery(event.target.value)}
                onKeyDown={(event) => { if (event.key === "Enter" && query.trim() && found.length) { event.preventDefault(); choose(found[0].student_id); } }}
              />
              <ul className="my-2 max-h-64 overflow-y-auto">
                {found.map((student) => (
                  <li key={student.student_id}>
                    <button type="button" aria-current={student.student_id === current ? "true" : undefined} onClick={() => choose(student.student_id)}
                      className={`w-full rounded-lg px-3 py-2 text-left hover:bg-slate-100 ${student.student_id === current ? "bg-brand-50" : ""}`}>
                      <span className="block truncate font-medium">{student.name}</span>
                      <span className="block text-xs text-slate-500">
                        {student.completed === 0 ? "No finished quiz yet" : `${student.completed} finished quiz${student.completed > 1 ? "zes" : ""}`}
                        {student.last_active && ` · last on ${new Date(student.last_active).toLocaleDateString()}`}
                      </span>
                    </button>
                  </li>
                ))}
                {students && found.length === 0 && <li className="px-3 py-2 text-slate-600">{students.length ? `Nobody is called “${query.trim()}”.` : "No students yet."}</li>}
                {!students && <li className="px-3 py-2 text-slate-600">Loading the students…</li>}
              </ul>
              <Button variant="secondary" className="w-full" onClick={() => setNewName(found.length ? "" : query.trim())}>Add a student</Button>
            </>
          ) : (
            <form className="space-y-2 p-1" onSubmit={(event) => { event.preventDefault(); void add(); }}>
              <label className="block">Name of the new student
                <input autoFocus className={`${field} mt-1`} maxLength={80} placeholder="ex. Amine Ben Salah" value={newName} onChange={(event) => setNewName(event.target.value)} />
              </label>
              <ErrorBanner error={error} />
              <div className="flex gap-2">
                <Button type="submit" disabled={saving || !newName.trim()}>{saving ? "Adding…" : "Add"}</Button>
                <Button variant="ghost" type="button" disabled={saving} onClick={() => { setNewName(null); setError(null); }}>Back to the list</Button>
              </div>
            </form>
          )}
        </div>
      )}
    </div>
  );
}
