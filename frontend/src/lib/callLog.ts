import { useSyncExternalStore } from "react";

export interface CallEntry {
  id: number;
  at: string;
  method: string;
  path: string;
  status: number | null;
  ms: number;
  request?: unknown;
  response?: unknown;
  error?: string;
}

const MAX_ENTRIES = 100;
let entries: CallEntry[] = [];
let counter = 0;
const listeners = new Set<() => void>();

export const callLog = {
  add(entry: Omit<CallEntry, "id" | "at">): void {
    counter += 1;
    entries = [{ ...entry, id: counter, at: new Date().toISOString() }, ...entries].slice(0, MAX_ENTRIES);
    listeners.forEach((listener) => listener());
  },
  clear(): void {
    entries = [];
    listeners.forEach((listener) => listener());
  },
  snapshot: () => entries,
  subscribe(listener: () => void): () => void {
    listeners.add(listener);
    return () => listeners.delete(listener);
  },
};

export function useCallLog(): CallEntry[] {
  return useSyncExternalStore(callLog.subscribe, callLog.snapshot);
}
