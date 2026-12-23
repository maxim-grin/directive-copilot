import { firstSentence } from "./firstSentence.ts";

const YES_NO = /^(?:yes|no)\.$/i;

/**
 * Splits an answer into a lead (its first sentence) and the body, with or without a
 * blank line. A lead that is only "Yes." or "No." takes the next sentence too, and a
 * lead never runs past a blank line. Returns null when there is no sentence end, and
 * the whole text is then shown plain. Only whitespace at the joins is dropped; the
 * body keeps its paragraph breaks.
 */
export function splitAnswer(
  answer: string,
): { lead: string; rest: string } | null {
  const text = answer.trim();
  const first = firstSentence(text);
  if (!first) return null;
  let lead = first.head;
  let rest = first.body;
  const blank = /\r?\n[ \t]*\r?\n/.exec(lead);
  if (blank) {
    // The first sentence runs over a paragraph break: the paragraph is the lead.
    rest = text.slice(blank.index + blank[0].length);
    lead = text.slice(0, blank.index);
  } else if (YES_NO.test(lead)) {
    const next = firstSentence(rest);
    if (next) {
      lead = `${lead} ${next.head}`;
      rest = next.body;
    }
  }
  return { lead, rest };
}

/** A lead this long is set smaller so it does not fill a phone screen. */
export const LONG_LEAD = 140;
