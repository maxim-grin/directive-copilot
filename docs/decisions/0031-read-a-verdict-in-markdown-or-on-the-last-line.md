# 0031: Read a verdict in Markdown, or alone on the last line

Status: Accepted
Date: 2026-12-17

## Context

[0027](0027-hold-when-the-judge-gives-no-verdict.md) holds an answer when the judge
replies with neither yes nor no. Nobody knew what those replies said. In 699 saved calls
there were 33: 25 verdicts in bold, 3 explanations with the verdict alone on the last
line, and 5 empty replies.

## Decision

1. Markdown marks and punctuation around the first word are ignored.
2. If the first word is not a verdict, a last line that is only a verdict counts, unless
   the reply was cut off.
3. Anything else is still held. 0027 does not change otherwise.

## Consequences

- 28 of the 33 replies are read: 24 yes and 4 no.
- The model that marks the eval answers is read the same way. So eval runs before and
  after this differ, and the baseline is measured again.
- An explanation that argues one way and ends on the other word counts as that word.
- The 5 empty replies are not fixed here.
