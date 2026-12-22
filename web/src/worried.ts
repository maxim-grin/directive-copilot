// Spaces, line breaks and every Unicode dash may sit between the digit groups.
const SEP = String.raw`[\s\p{Pd}]*`;
const NUMBER = new RegExp(
  String.raw`(?<!\d)1${SEP}800${SEP}222${SEP}6514(?!\d)`,
  "u",
);

/**
 * True when a cited quote holds the AER 24-hour number 1-800-222-6514, however its
 * groups are spaced, wrapped or hyphenated. Matching groups, not stripped digits, so
 * a digit right after the number ("6514 24 hours") cannot hide it.
 */
export function showWorried(citations: { quote: string }[]): boolean {
  return citations.some((c) => NUMBER.test(c.quote));
}
