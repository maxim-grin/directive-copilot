# 0029: Answers say what was not found, not what the directives lack

Status: Accepted
Date: 2026-12-17

## Context

The prompt told the model to say what is missing, and to refuse with "the directives do
not state it". The model sees six passages, not the directives, so it cannot know that.

Of the 17 answers marked wrong by hand, 14 make a false claim of this kind. In two eval
runs, 16 of 75 refusals made it about a question that the directives do answer. In
three runs the judge held 38 of 92 answers with such a sentence, and 6 of 61 without.

## Decision

1. The model never claims, in any words, that something is not in the directives, unless
   a passage says so. It says "I couldn't find ... in the directives", in answers and in
   refusals.
2. An answer names a gap only if the question asks about it.
3. An answer starts with the direct answer, in everyday words: "Yes, if ..." or "No,
   unless ...", or what it depends on when that is a fact about one site. Numbers,
   limits, deadlines and conditions stay exact.
4. Not finding a rule is never turned into a no, and an answer found for some cases is
   worded to cover only those.

When to refuse, quotes and citations do not change.

## Consequences

- Someone may not learn of a gap that they did not ask about.
- The expected answers in the evals still say "the directives do not state". The code
  that marks answers may call a good refusal wrong for its words, so every failed
  refusal is read before it counts against a change.
- The judge may still hold an answer that says "I couldn't find", because no cited text
  supports that either.
- Only the prompt holds this rule. A unit test pins its words, but only an eval run
  shows whether the model follows it.
