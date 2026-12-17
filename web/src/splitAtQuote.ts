/**
 * Splits chunk text into plain and marked segments that concatenate back to `text`.
 * Each quote is marked at its first occurrence, whatever whitespace is between its
 * words, as the server's check does; empty or missing quotes mark nothing, and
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

function find(
  text: string,
  quote: string,
): { from: number; to: number } | null {
  const words = quote.trim().split(/\s+/);
  const pattern = words
    .map((w) => w.replace(/[\\^$.*+?()[\]{}|]/g, "\\$&"))
    .join("\\s+");
  const hit = pattern === "" ? null : new RegExp(pattern).exec(text);
  return hit && { from: hit.index, to: hit.index + hit[0].length };
}
