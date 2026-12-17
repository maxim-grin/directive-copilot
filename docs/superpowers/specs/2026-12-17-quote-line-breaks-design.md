# Quotes that differ only in line breaks: design

A quote passes the check when it differs from the stored text only in whitespace.

## Intent

The app holds right answers because the model copied a list onto one line. The stored
text has line breaks around `a)` and `b)`, the quote has spaces, and the check is an
exact substring test.

## Evidence

In three runs since BM25, six answers were held for this alone, all to
`flare-went-out`: `baseline-1` attempts 1, 2 and 3, `baseline-2` attempt 1, and #55's
run attempts 1 and 3. All six quote 060 8.10.4 across its list.

A trial of the new check on the quotes saved in both baseline files, 2026-12-17:

| | `baseline-1` | `baseline-2` |
| --- | --- | --- |
| Quotes of answers (refusals are never checked) | 137 | 141 |
| Old check gives the saved result | all | all |
| **Result changes from fail to pass** | **4** | **1** |
| Still fail | 4 | 3 |

The five that change are the `flare-went-out` ones and no others: 060 8.10.4 in four
attempts, and 060 7.3 in `baseline-1` attempt 2. The seven that still fail differ in
words or symbols (4) or in the case of one letter (3).

## Design

`citation_is_valid` in `copilot/grading.py` turns every run of whitespace into one
space, in the quote and in the chunk, and then does the same substring test. Grading,
the review queue and the evals all call this function, so nothing else checks quotes.

- A space where the text has none still fails: "off- lease" is not "off-lease".
- The quote must still name a retrieved chunk, and a blank quote still fails.
- The prompt keeps asking for an exact substring.
- The quote is stored and shown as the model wrote it.

**The review page must follow.** `splitAtQuote` in `ReviewDetailPage.tsx` finds the
quote with an exact search, so a quote that now passes would be marked "quote checked"
with nothing highlighted. It gets the same rule.

**This reverses a decision.** Record 0020 keeps the test exact, and its spec rejected
this option because a released quote is then not a literal substring of its chunk. 0020
joined wrapped lines instead, but it keeps the breaks between list items on purpose, so
these quotes can never pass. A new record, 0026, says this and amends 0020 and 0002.

## Still fails, with a test for each

| Case | Example |
| --- | --- |
| Shortened with `...`, `…` or `[...]` | Any cut quote |
| Changed words | "chief administrative officer" where table 1 says "chief administrator" |
| Changed case of the first letter | `baseline-1` `pro-flare-heating-value` attempt 2 |
| A space added or removed inside a word | "off- lease" |

## How we know it works

- Unit tests for the table above, and for the real 8.10.4 and 7.3 quotes passing.
- A web test: a quote with spaces highlights text with line breaks.
- The replay above, run again on the final code, with every changed quote listed in the
  pull request. No eval run. The replay is not committed, because the baseline files
  will be replaced.

## What it does not promise

These answers now go to the judge, which can still hold them: it held `baseline-2`
attempt 2, whose quotes were valid. The evals' quote rate also goes up without a change
in the app's answers: the same answers would score 53 and 54 of 57, not 50 and 53. 0026
says so, because a comparison does not warn about it.

## Not in this change

Quotes shortened with dots, case, punctuation, `10^3` for `10³`, the prompt, and how
text is stored. No ingest is needed.
