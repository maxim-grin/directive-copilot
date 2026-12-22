/**
 * Splits an answer at its first blank line into the short answer and the details.
 * `rest` is null when there is no blank line, as in every answer stored before the
 * shape existed and in a reviewer's edit that removed it; the whole text is then
 * the lead. Nothing but that blank line is dropped, and the text is never parsed.
 */
export function splitAnswer(answer: string): {
  lead: string;
  rest: string | null;
} {
  const text = answer.trim();
  const match = /^([\s\S]*?)\r?\n[ \t]*\r?\n([\s\S]*)$/.exec(text);
  return match
    ? { lead: match[1], rest: match[2] }
    : { lead: text, rest: null };
}
