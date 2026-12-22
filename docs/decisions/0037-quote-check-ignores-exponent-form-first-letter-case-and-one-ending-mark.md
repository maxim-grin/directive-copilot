# 0037: The quote check also ignores the exponent form, the first letter's case and one ending mark

Status: Accepted
Date: 2026-12-22

## Context

[0026](0026-quotes-may-differ-in-whitespace.md) ended by saying to revisit if right
answers were still held for quotes that differ in some other harmless way. Over four
eval runs, 15 answers were held over a quote and 12 of them had the right words. The
count is the owner's, from reading them; it is not recomputed here. The differences
were a `³` written `^3`, a first letter in the other case, a mark at the end, and a
quote taken from another chunk of the same section than the one cited.

## Decision

This extends 0026. Its rule 1 still holds; rule 2 now has these exceptions, and only
these.

1. `^2` and `²` count as the same, and so do `^3` and `³`, in the quote and in the chunk.
2. The case of the quote's first letter is ignored. Any other case still differs.
3. One of `.,;:!?` at the end of the quote is ignored. A quote ending in `...` still fails.
4. A quote that is not in the cited chunk passes if it is in another retrieved chunk
   of the same directive and section. The citation is then stored and released with
   that chunk's id; the quote stays as the model wrote it. A chunk that was not
   retrieved, in the same section or not, never passes.
5. A changed word ("combustor" for "combustion"), a different number or any other
   character still fails.

The review page highlights quotes by the same rule. The judge is unchanged.

## Consequences

- A released quote may differ from its chunk in those four ways. Its words and numbers
  are still the directive's.
- A citation can name a chunk the model did not cite. The judge sees that chunk's text.
- The evals' quote rate rises for the same answers, as it did after 0026, and a
  comparison does not warn about it.
- Revisit if a held answer is still held for a quote with the right words.
