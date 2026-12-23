// Reworded from eval cases; the meaning of each is checked against the directives.
// A suggested question must be close to an eval case that passes reliably, or the app
// suggests what it cannot answer. Same rule for the example in _OFF_TOPIC_ANSWER.
export const EXAMPLES = [
  "If a flare's flame goes out and gas can be smelled nearby, how fast must it be fixed?",
  "There's a flare near our house that keeps putting out thick black smoke. Is that allowed?",
  "How often must the inside parts of a gas meter be inspected?",
  "What opacity limit applies to black smoke from nonroutine or emergency flaring?",
  "What's the minimum heating value for gas sent to a flare?",
  "What's the maximum uncertainty allowed for the monthly volume of a 5 m3/d light oil well in a proration battery?",
];

/** Up to three examples to suggest, never the text in the box or the question just answered. */
export function exampleChips(boxText: string, asked?: string): string[] {
  const skip = [boxText, asked ?? ""].map((s) => s.trim());
  return EXAMPLES.filter((e) => !skip.includes(e)).slice(0, 3);
}
