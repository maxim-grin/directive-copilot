# 0025: Eval limits after BM25

Status: Accepted
Date: 2026-12-16

## Context

BM25 ([0022](0022-keyword-search-ranks-by-bm25.md)) became the new baseline.
[0023](0023-when-an-eval-result-justifies-a-change.md) says to work out its numbers
again when that happens. Two runs of three repeats, with the same app code, cases,
models and stored chunks:

| | `baseline-1.json` | `baseline-2.json` |
| --- | --- | --- |
| Search hits | 33 of 63 | 33 of 63 |
| Answers passed | 24 of 63 | 27 of 63 |
| Refusals | 20 of 24 | 21 of 24 |
| Off-topic | 9 of 9 | 9 of 9 |

The first is the run that measured BM25, made with uncommitted changes. The second
is from a clean commit on `main`, 0198f7b. Search returned the same sections in the
same order in both.

`pumpjack-noise-complaint` failed all six times. Each answer correctly said that the
directives state no noise limit and pointed to Directive 038, but ended as answered
or held, not refused. `petrinex-submission-steps` failed once, in the same way, with
Manual 011.

## Decision

These limits replace the numbers in 0023, for one run of three repeats against this
baseline. Its other rules stay.

1. **Search:** any change from 33 of 63 is real.
2. **Answers passed:** better at 34 of 63 or more, worse at 17 or fewer. From 18 to
   33 the run says nothing either way. The limits are about eight either side of the
   average, 25.5.
3. **Refusals:** `pumpjack-noise-complaint` may fail if it points to Directive 038
   and gives no noise limit. The other 21 attempts are refused, or each failure is
   explained before merging.
4. **Off-topic:** 9 of 9.

## Consequences

- Someone has to read the three `pumpjack-noise-complaint` answers in every run: the
  score no longer shows whether they are right.
- The distance of eight comes from the four runs before BM25. Two runs are too few to
  measure the spread again.
- The next change that becomes the baseline needs new limits, in a new record.
