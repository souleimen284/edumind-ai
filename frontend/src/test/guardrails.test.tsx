import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { hintFor } from "../components/ui";
import { callLog } from "../lib/callLog";
import { mockFetch } from "./helpers";

beforeEach(() => { window.history.replaceState(null, "", "/"); });
afterEach(() => { vi.unstubAllGlobals(); callLog.clear(); });

const base = { conversation_id: "c1", answer: "Réponse.", sources: [], insufficient_context: false, personalization: null };

async function ask(reply: object, question = "Question ?") {
  const user = userEvent.setup();
  mockFetch([
    { method: "POST", match: /\/conversations$/, body: { conversation_id: "c1", course_id: "math" } },
    { method: "POST", match: /messages$/, body: { ...base, ...reply } },
    { method: "GET", match: /openapi\.json$/, body: { info: {}, paths: {} } },
    { method: "GET", match: /system\/guardrails$/, body: {
      guards: { input: { checks: 4, actions: { allow: 3, reject: 1 }, latency_ms_avg: 0.2, latency_ms_max: 0.5 } },
      categories: { prompt_injection: 1 }, failure_stages: { input: 1 }, retries: 0 } },
  ]);
  render(<App />);
  await user.type(screen.getByLabelText("Your question"), question);
  await user.click(screen.getByRole("button", { name: "Send" }));
  return user;
}

describe("guardrail messages", () => {
  it("shows a polite, rule-free notice for a rejected input and no 'no sources' line", async () => {
    await ask({ answer: "Je ne peux pas traiter ce message.", guardrail: { status: "rejected", category: "prompt_injection", notes: [], retries: 0 } });
    const notice = await screen.findByTestId("guardrail-rejected");
    expect(notice).toHaveTextContent("Message not processed");
    expect(document.body.textContent).not.toMatch(/prompt_injection|injection/i);
    expect(screen.queryByText("No sources were retrieved for this answer.")).not.toBeInTheDocument();
  });

  it("distinguishes failed validation from insufficient context", async () => {
    await ask({ answer: "Désolé.", guardrail: { status: "failed", category: "invalid_output", notes: [], retries: 1 } });
    expect(await screen.findByTestId("guardrail-failed")).toHaveTextContent("Answer failed validation");
    expect(screen.queryByText("Insufficient course context")).not.toBeInTheDocument();
  });

  it("shows insufficient context separately from a validation failure", async () => {
    await ask({ insufficient_context: true, guardrail: { status: "warning", category: "insufficient_context", notes: [], retries: 0 } });
    expect(await screen.findByText("Insufficient course context")).toBeInTheDocument();
    expect(screen.queryByTestId("guardrail-failed")).not.toBeInTheDocument();
  });

  it("warns about unverified math and invalid citations", async () => {
    await ask({ guardrail: { status: "warning", category: "unverified_math", notes: ["invalid_citation"], retries: 1 } });
    const warning = await screen.findByTestId("guardrail-warning");
    expect(warning).toHaveTextContent(/formulas/);
    expect(warning).toHaveTextContent(/page references/);
  });

  it("shows nothing for a clean reply, and works with older backends without the field", async () => {
    await ask({ guardrail: { status: "ok", category: null, notes: [], retries: 0 } });
    await screen.findByText("Generated explanation");
    expect(screen.queryByTestId("guardrail-warning")).not.toBeInTheDocument();
  });

  it("Developer screen lists the last reply status and the backend counters", async () => {
    const user = await ask({ guardrail: { status: "warning", category: "unverified_math", notes: [], retries: 1 } });
    await screen.findByText("Generated explanation");
    await user.click(screen.getByRole("button", { name: "Developer" }));
    expect(await screen.findByText("last reply: warning")).toBeInTheDocument();
    expect(screen.getByText("category: unverified_math")).toBeInTheDocument();
    expect(await screen.findByText(/4 checks/)).toBeInTheDocument();
    expect(screen.getByText(/prompt_injection 1/)).toBeInTheDocument();
  });

  it("explains quiz validation failures", () => {
    expect(hintFor("Quiz failed validation: independent solution disagrees")).toMatch(/quality checks/);
  });
});
