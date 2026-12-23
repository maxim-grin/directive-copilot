/**
 * Splits text at its first sentence end (`.`, `?` or `!` followed by whitespace or the end).
 * "e.g.", "i.e." and "Dir." do not end one. Returns null when there is none. A refusal has no reliable blank line, so splitAnswer cannot do this.
 */
export function firstSentence(
  text: string,
): { head: string; body: string } | null {
  // The lookahead keeps "1.5 km" and "7.12" whole; the first group skips three abbreviations.
  const m = /^((?:e\.g\.|i\.e\.|Dir\.|[\s\S])*?[.?!])(?=\s|$)/.exec(text);
  if (!m?.[1]) return null;
  return { head: m[1], body: text.slice(m[1].length).trim() };
}
