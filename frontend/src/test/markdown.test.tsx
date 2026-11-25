import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Markdown } from "../components/Markdown";

const katexCount = (container: HTMLElement) => container.querySelectorAll(".katex").length;

describe("Markdown with KaTeX", () => {
  it.each([
    ["fraction", "$\\frac{a}{b}$", "frac"],
    ["polynomial", "$x^2 + 2x + 1$", "x"],
    ["second derivative", "$f''(x) = -6x - 6$", "f"],
    ["radical", "$\\sqrt{x^2 + 1}$", "sqrt"],
    ["product rule", "$(u \\cdot v)' = u'v + uv'$", "u"],
    ["subscript", "$x_0 = -1$", "x"],
  ])("renders inline %s", (_name, source) => {
    const { container } = render(<Markdown>{source}</Markdown>);
    expect(katexCount(container)).toBeGreaterThan(0);
    expect(container.querySelector(".katex-error")).toBeNull();
  });

  it("renders block equations and \\[ \\] / \\( \\) delimiters", () => {
    const { container } = render(<Markdown>{"Texte\n\n$$\\int_0^1 x\\,dx = \\frac{1}{2}$$\n\nEt \\(a^2\\) puis \\[b^2\\]"}</Markdown>);
    expect(container.querySelectorAll(".katex-display").length).toBe(2);
    expect(container.querySelectorAll(".katex").length).toBe(3);
  });

  it("renders a matrix", () => {
    const { container } = render(<Markdown>{"$$\\begin{pmatrix} 1 & 2 \\\\ 3 & 4 \\end{pmatrix}$$"}</Markdown>);
    expect(container.querySelector(".katex-error")).toBeNull();
    expect(container.querySelector(".katex-display")).not.toBeNull();
  });

  it("mixes Markdown and LaTeX, and keeps code blocks as code", () => {
    const { container } = render(<Markdown>{"**Règle** : $u'v$\n\n- un\n- deux\n\n```python\nprint('$x$')\n```"}</Markdown>);
    expect(container.querySelector("strong")?.textContent).toBe("Règle");
    expect(container.querySelectorAll("li").length).toBe(2);
    expect(container.querySelector("pre code")?.textContent).toContain("print('$x$')");
    expect(katexCount(container.querySelector("p") as HTMLElement)).toBe(1);
  });

  it("does not crash on invalid LaTeX and still renders the rest", () => {
    const { container } = render(<Markdown>{"Avant $\\frac{a}{$ après $x^2$ fin"}</Markdown>);
    expect(container.textContent).toContain("Avant");
    expect(container.textContent).toContain("fin");
    expect(container.querySelector(".katex-error, .katex")).not.toBeNull();
  });
});
