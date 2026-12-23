/**
 * Splits chunk text into plain and marked segments that concatenate back to `text`.
 * Each quote is marked at its first occurrence, whatever whitespace is between its
 * words, as the server's check does (which also ignores the case of the first
 * letter, one mark at the end, and ^2 or ^3 against ² or ³); empty or missing quotes mark nothing, and
 * overlapping or touching ranges merge so no character is printed twice.
 */
export function splitAtQuote(
  text: string,
  quotes: string[],
): { text: string; hit: boolean }[] {
  const ranges = quotes
    .map((q) => find(text, q))
    .filter((r) => r !== null)
    .sort((x, y) => x.from - y.from);
  const merged: { from: number; to: number }[] = [];
  for (const r of ranges) {
    const last = merged[merged.length - 1];
    if (last && r.from <= last.to) last.to = Math.max(last.to, r.to);
    else merged.push({ ...r });
  }
  const out: { text: string; hit: boolean }[] = [];
  let pos = 0;
  for (const r of merged) {
    if (r.from > pos) out.push({ text: text.slice(pos, r.from), hit: false });
    out.push({ text: text.slice(r.from, r.to), hit: true });
    pos = r.to;
  }
  if (pos < text.length) out.push({ text: text.slice(pos), hit: false });
  return out;
}

const ENDING_MARK = /[.,;:!?]$/;

function find(
  text: string,
  quote: string,
): { from: number; to: number } | null {
  const trimmed = quote.trim();
  const words = trimmed.replace(ENDING_MARK, "").split(/\s+/);
  const first = words[0].charAt(0);
  // Only the first letter's case is ignored.
  const head =
    first.toLowerCase() !== first.toUpperCase()
      ? `[${first.toLowerCase()}${first.toUpperCase()}]`
      : exponents(escape(first));
  words[0] = words[0].slice(1);
  // A mark the quote ends with is marked too when the text has one there.
  const tail = ENDING_MARK.test(trimmed) ? "[.,;:!?]?" : "";
  const pattern =
    head + words.map((w) => exponents(escape(w))).join("\\s+") + tail;
  const hit = first === "" ? null : new RegExp(pattern).exec(text);
  return hit && { from: hit.index, to: hit.index + hit[0].length };
}

function escape(word: string): string {
  return word.replace(/[\\^$.*+?()[\]{}|]/g, "\\$&");
}

/** Lets ^2 and ² (and ^3 and ³) match each other. */
function exponents(pattern: string): string {
  return pattern.replace(/\\\^([23])|([²³])/g, (_, digit, sup) => {
    const n = digit ?? (sup === "²" ? "2" : "3");
    return `(?:\\^${n}|${n === "2" ? "²" : "³"})`;
  });
}
