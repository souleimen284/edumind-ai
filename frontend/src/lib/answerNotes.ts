/**
 * The math tutor appends honest check results to an answer as lines starting with "Note:"
 * (unsupported cited pages, unreliable pages, formulas absent from the retrieved text).
 * The API has no separate field for them, so they are split off the answer text here.
 */
export interface SplitAnswer {
  body: string;
  notes: string[];
}

export function splitAnswerNotes(answer: string): SplitAnswer {
  const lines = answer.replace(/\r\n/g, "\n").split("\n");
  const notes: string[] = [];
  let end = lines.length;
  while (end > 0) {
    const line = lines[end - 1].trim();
    if (line === "") {
      end -= 1;
    } else if (/^(\*\*|_|\*)?note\s*:/i.test(line)) {
      notes.unshift(line.replace(/^(\*\*|_|\*)+|(\*\*|_|\*)+$/g, "").trim());
      end -= 1;
    } else {
      break;
    }
  }
  return { body: lines.slice(0, end).join("\n").trimEnd(), notes };
}
