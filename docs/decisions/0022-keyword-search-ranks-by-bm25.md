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

The owner's first eval run, each question asked once on 0.8.0, found every
expected section for 8 of the 21 with both sides joined. A question that used the directive's own words, "opacity" and
"black smoke", missed its section.

## Decision

- The keyword side ranks by BM25 with the usual constants, `k1 = 1.2` and
  `b = 0.75`. They are never tuned on the eval questions.
- The search query computes it from the stored `tsv` column. No Postgres
  extension, no new service, no migration and no new ingest.
- The vector side, the fusion and the six results are unchanged.

## Consequences

- Every search reads the words of every chunk. With 610 chunks the median search
  went from 14 to 61 ms on a local Postgres, against about 2.4 s for an answer.
  The cost grows with the number of chunks, about 0.1 ms each. Store word counts
  and lengths at ingest if search passes about 250 ms, which is near 2,500 chunks
  on the same machine.
- Adding a directive changes how rare each word is, so it can reorder results for
  questions about the others.
- BM25 only matches shared words. Everyday wording that shares few with the
  directives still depends on the vector side.
