# 0026: Quotes may differ from the directive in whitespace

Status: Accepted
Date: 2026-12-17

## Context

[0020](0020-normalize-directive-text-at-ingest.md) joins wrapped lines at ingest and
keeps the quote check an exact substring test. It keeps the line breaks between list
items and table cells on purpose. The model often copies a list onto one line, so its
quote can never match, and a right answer is held.

In three eval runs after [0022](0022-keyword-search-ranks-by-bm25.md), six answers were
held for this alone. All six were to `flare-went-out` and quoted 060 8.10.4 across its
list.

## Decision

This amends the exact test in 0020 and in
[0002](0002-confidence-comes-from-a-pluggable-judge.md).

1. Every run of whitespace, in the quote and in the chunk, counts as one space. Then the
   quote must be a substring of the chunk, as before.
2. Nothing else is ignored. A quote still fails if it is shortened with dots, if a word,
   a symbol or the case of a letter differs, or if a space is added or removed inside a
   word.
3. The quote is stored and shown as the model wrote it. The prompt still asks for an
   exact substring.
4. The review page highlights quotes by the same rule.

Replayed on the 278 quotes of answers in the two baseline files of
[0025](0025-eval-limits-after-bm25.md): five change from fail to pass, all in
`flare-went-out`, and seven still fail.

## Consequences

- A released quote may not be a literal substring of its chunk. Its words, their order
  and their punctuation are still the directive's. 0020 rejected this for that reason.
- A quote can run across list items or table cells as if they were one line. It could
  before too, by copying the line breaks.
- These answers now reach the judge, which can still hold them.
- The evals' quote rate rises for the same answers: the two baseline files would show 53
  and 54 of 57, not 50 and 53. A comparison does not warn about it.
- Revisit if right answers are still held for quotes that differ in some other harmless
  way, such as the case of the first letter.
