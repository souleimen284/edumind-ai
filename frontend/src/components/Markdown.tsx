import { Component, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import rehypeKatex from "rehype-katex";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import { normalizeMath } from "../lib/latex";

class Boundary extends Component<{ fallback: string; children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    // If rendering ever throws, show the raw text instead of a blank page.
    return this.state.failed ? <pre className="whitespace-pre-wrap text-sm">{this.props.fallback}</pre> : this.props.children;
  }
}

/** Markdown with GitHub tables plus KaTeX math ($…$, $$…$$, \(…\), \[…\]). Invalid LaTeX is shown, not thrown. */
export function Markdown({ children, className = "" }: { children: string; className?: string }) {
  return (
    <div className={`prose-math ${className}`}>
      <Boundary fallback={children}>
        <ReactMarkdown
          remarkPlugins={[remarkGfm, remarkMath]}
          rehypePlugins={[[rehypeKatex, { throwOnError: false, errorColor: "#b91c1c", strict: "ignore" }]]}
        >
          {normalizeMath(children)}
        </ReactMarkdown>
      </Boundary>
    </div>
  );
}
