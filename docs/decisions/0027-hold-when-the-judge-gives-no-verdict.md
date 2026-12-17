# 0027: Hold an answer when the judge gives no verdict

Status: Accepted
Date: 2026-12-17

## Context

The judge is asked for one word, yes or no. Any other reply raised an error and the run
failed, so the customer got nothing and no reviewer saw the answer.

This ended 7 attempts in three eval runs after
[0022](0022-keyword-search-ranks-by-bm25.md). Nobody knows what those replies said,
because nothing records them.

## Decision

This adds to [0002](0002-confidence-comes-from-a-pluggable-judge.md).

1. When the judge replies with neither yes nor no, the answer is held for review with
   confidence 0. The missing verdict is stored as none, and the page says "no verdict".
2. The judge is not asked again. After an unreadable "supported", "on topic" is not
   asked either, because the answer is held anyway.
3. An outage still fails the run: an error, a timeout or a refused key, also when the
   provider reports the error as the reply's finish reason.
4. The log says which verdict is missing, the reply's length and its finish reason. It
   never holds the reply's text, which can quote the customer.

## Consequences

- In the evals these attempts move from failed to held. They still do not pass, so the
  score does not rise.
- The evals' own marking does not change: after two unreadable replies an attempt stays
  unmarked and the run is incomplete. Answers that used to fail are now marked too, so
  this can happen slightly more often.
- A comparison with an older run warns that the code that marks answers differs. The
  verdicts are read the same way.
- A judge that always replies badly fills the queue instead of failing runs. The queue
  and the log show it.
- Revisit the retry once it is known what the replies say.
