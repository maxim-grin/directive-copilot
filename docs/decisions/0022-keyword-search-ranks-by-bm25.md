# 0022: Keyword search ranks by BM25, computed in the query

Status: Accepted
Date: 2026-12-16

## Context

Search joins a vector ranking and a keyword ranking. The keyword side used
Postgres's `ts_rank_cd`, which does not know how rare a word is: "gas" is in 426
of the 610 chunks and "opacity" in one, and both counted the same. Long chunks
that repeat "gas" and "flare" won.

On the 21 answerable questions of the first eval set, keywords alone put every
expected section in the top 6 for:

| Ranking | Questions |
| --- | --- |
| `ts_rank_cd` | 0 |
| `ts_rank` | 10 |
| BM25 | 13 |

With both sides joined, each of the two baseline eval runs found every expected
section for 10 of the 21. A question that used the directive's own words,
"opacity" and "black smoke", missed its section in both.

## Decision

- The keyword side ranks by BM25 with the usual constants, `k1 = 1.2` and
  `b = 0.75`. They are never tuned on the eval questions.
- The search query computes it from the stored `tsv` column. No Postgres
  extension, no new service, no migration and no new ingest.
- The vector side, the fusion and the six results are unchanged.

## Result

One eval run of three repeats against the baseline, judged by
[0023](0023-when-an-eval-result-justifies-a-change.md):

| | Baseline runs | With BM25 |
| --- | --- | --- |
| Search hits | 30 and 30 of 63 | 33 of 63 |
| Answers passed | 22 and 16 of 63 | 24 of 63, which says nothing either way |
| Refusals | 24 and 24 of 24 | 20 of 24 |

**Refusals.** All four failures are correct answers: `pumpjack-noise-complaint`
three times and `petrinex-submission-steps` once. They say that the directives do
not state it and point to Directive 038 or Manual 011, with valid quotes. They
ended as answered or held, so they do not count as refused.

**Three cases lost their search hit.** Everyday words that are rare in the
directives count for a lot and pull in the wrong sections. Of the 610 chunks:

- `flare-who-to-contact` lost 060 2.2 and now wrongly says that no phone number is
  given. "Call" is in 3 chunks and "write" in 8, so 060 7.9 and 017 7.4.1.4 lead.
  060 2.2 is 23rd by keywords, and only the first 20 count.
- `flare-warn-neighbours` now gets only the second half of table 1 in 060 2.3, so it
  gives 0.5 km and leaves out 1.5 and 3 km. The eval judge wrongly passed it.
  "Nearby" is in 4 chunks and "live" in 15, none of them 060 2.3. The chunk with the
  whole table is 65th by keywords and the one with its second half 11th.
- `flare-any-rules` lost its listed sections, but its answers still name real
  restrictions. "Pollute" is in one chunk, in 060 9, and "environment" in 6. The
  sections found before, 060 6.1 and 6.2, are about 70th by keywords. Two other
  listed sections are 1st and 5th, but the fusion prefers a chunk that both sides
  rank over one that only the keywords do.

The constants, the fusion and the cases are not changed to win them back.

## Consequences

- A question in everyday words can do worse than before. `flare-who-to-contact` now
  gets a wrong answer where it had a right one.
- Every search reads the words of every chunk. With 610 chunks the median search
  went from 14 to 61 ms on a local Postgres, against 4 to 7 s for an answer.
  The cost grows with the number of chunks, about 0.1 ms each. Store word counts
  and lengths at ingest if search passes about 250 ms, which is near 2,500 chunks
  on the same machine.
- Adding a directive changes how rare each word is, so it can reorder results for
  questions about the others.
- BM25 only matches shared words. Everyday wording that shares few with the
  directives still depends on the vector side.
