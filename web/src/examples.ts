// Reworded from eval cases; the meaning of each is checked against the directives.
export const EXAMPLES = [
  "There's a flare near our house that keeps putting out thick black smoke. Is that allowed?",
  "How often must the inside parts of a gas meter be inspected?",
  "Our gas battery flares about 800 m3 a day on average. Do we need a flare meter?",
  "What opacity limit applies to black smoke from nonroutine or emergency flaring?",
  "What's the minimum heating value for gas sent to a flare?",
  "What's the maximum uncertainty allowed for the monthly volume of a 5 m3/d light oil well in a proration battery?",
];

/** Up to three examples to suggest, never the text in the box or the question just answered. */
export function exampleChips(boxText: string, asked?: string): string[] {
  const skip = [boxText, asked ?? ""].map((s) => s.trim());
  return EXAMPLES.filter((e) => !skip.includes(e)).slice(0, 3);
}
