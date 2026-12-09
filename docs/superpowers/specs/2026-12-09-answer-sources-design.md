# Answer sources for the asker: design

Show an answer's citations once per source, not once per quote.

## Intent

The asker is the customer, and their experience comes first. Today
`AnswerCard` prints, for every citation, the quote, a "Directive N, section S,
edition E" line, a PDF link and an "In the PDF, search for section S" hint. An
answer with three quotes from one section prints the same source block three
times, and the answer is buried under it. The owner picked layout D from four
mockups: the answer first, one line of sources, the quotes behind a disclosure.

## Evidence

- The 72/120/336 hours answer (Directive 060 section 3.2, three quotes) printed
  that source line, link and hint three times.
- A held comparison draft cites Directive 017 §4.3.3.1 twice, §7.5.4.2 once
  and Directive 060 §6.3 once: two directives, three sections, four quotes.
- Code: `web/src/AnswerCard.tsx` maps each citation to its own `<li>`. The type
  is `CitationOut` (`quote`, `directive`, `edition`, `section`, `source_url`;
  `directive` is `null` for a quote whose chunk was not retrieved). The card
  is used by `AskPage` and `RunPage`.

## Goals

- The answer is the first thing read, with its sources on one line beneath.
- Each PDF link appears once per directive; each section once per directive.
- The quoted text is one click away, grouped by directive then section.
- A page with one citation still reads well.

## Non-goals and anti-goals

- No API or schema change; grouping happens in the web app from existing
  fields.
- No relevance ordering: order of first appearance in the draft. Nothing
  today says which quote matters more, and inventing a score is a separate
  decision.
- No link from a sentence of the answer to its quote (the draft does not tie
  them).
- Not the reviewer's page, which has its own repeated chunk text (a separate
  change).
- Anti-goal: hiding that a quote exists. The disclosure shows the count.
- Anti-goal: any model output rendered as markup. Everything stays text.

## Approaches

- **A. Today.** Rejected, the problem.
- **B. Grouped by section**, one source line per section with its quotes.
- **C. Grouped by directive**, a link once per directive, section chips on
  quotes.
- **D. Answer, one sources line, quotes collapsed.** **Chosen by the owner**
  after seeing all four on two real samples.

## Design

- Below the answer: `Sources:` then, per directive in order of first
  appearance, the link text `Directive 060 (PDF)` (a link when `source_url` is
  https, plain text otherwise) followed by one chip per distinct section
  (`§3.2`). My call: the link sits on the sources line, not inside the
  disclosure, so the asker can open the PDF without expanding anything.
- A native `<details>` (closed) titled `Show the quoted text (N)`; inside,
  per directive a heading with its edition, then per section a label with the
  hint "search for section S in the PDF", then that section's quotes in
  citation order. No script.
- A quote with `directive === null` goes in a final group `Source not among
  the retrieved text` with no chip or link, and counts toward N.
- The not-answerable branch and the cost line are unchanged.
- The grouping is a pure function in its own file (`web/src/groupCitations.ts`)
  taking `Citation[]`, so it can be read and reasoned about apart from the
  markup.

## Constraints

- The web gate is type-check, lint and build; the app has no web test runner
  and this change does not add one.
- `make api-types` output is untouched.
- Keyboard and screen-reader use come from the native `<details>`; chips are
  plain text, not buttons.

## Left to the builder

Class names and styling; wording of the disclosure beyond the count; where the
grouping helper's types live.

## Tests

No runner, so: type-check, lint and build pass; and the page is shown by hand
for the two mockup samples (one directive three quotes; two directives four
quotes) plus a single-citation answer and a `directive === null` citation,
reported with what was not checked in a browser.
