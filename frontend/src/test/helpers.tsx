import { vi } from "vitest";

export interface Route {
  method: string;
  match: RegExp;
  status?: number;
  body?: unknown;
  /** Return a response per call (overrides body). */
  handler?: (url: string, init?: RequestInit) => { status?: number; body?: unknown } | Promise<{ status?: number; body?: unknown }>;
}

/** Stubs fetch with route-matched JSON responses and records every call. */
export function mockFetch(routes: Route[]) {
  const calls: { method: string; url: string; body: unknown }[] = [];
  const spy = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method ?? "GET").toUpperCase();
    calls.push({ method, url, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    const route = routes.find((r) => r.method === method && r.match.test(url));
    if (!route) return new Response(JSON.stringify({ detail: `no mock for ${method} ${url}` }), { status: 599 });
    const result = route.handler ? await route.handler(url, init) : { status: route.status, body: route.body };
    const status = result.status ?? 200;
    return new Response(status === 204 ? null : JSON.stringify(result.body ?? null), {
      status, headers: { "Content-Type": "application/json" },
    });
  });
  vi.stubGlobal("fetch", spy);
  return { calls, spy };
}
