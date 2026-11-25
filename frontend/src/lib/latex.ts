/**
 * remark-math understands $…$ and $$…$$. LLMs also emit \( … \) and \[ … \], and put $$…$$ on one line
 * (which would render inline); normalize those, leaving fenced and inline code untouched.
 */
export function normalizeMath(markdown: string): string {
  const parts = markdown.split(/(```[\s\S]*?```|`[^`\n]*`)/g);
  return parts
    .map((part, index) =>
      index % 2 === 1
        ? part
        : part
            .replace(/\\\[([\s\S]+?)\\\]/g, (_m, inner: string) => `\n$$\n${inner.trim()}\n$$\n`)
            // A one-line $$…$$ is parsed as inline math; promote it to a display block.
            .replace(/\$\$([^\n$]+?)\$\$/g, (_m, inner: string) => `\n\n$$\n${inner.trim()}\n$$\n\n`)
            .replace(/\\\(([\s\S]+?)\\\)/g, (_m, inner: string) => `$${inner.trim()}$`),
    )
    .join("");
}
