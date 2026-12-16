# 0023: When an eval result justifies a change

Status: Accepted
Date: 2026-12-16

## Context

[0021](0021-evals-run-from-a-working-tree.md) left one thing open: how big a
difference between two eval runs has to be before it counts.

Four runs with no change to the app, each asking every case three times:

| Run | Answers passed | Search hits |
| --- | --- | --- |
| 1 | 19 of 63 | 30 of 63 |
| 2 | 15 of 63 | 30 of 63 |
| 3 | 22 of 63 | 30 of 63 |
| 4 | 16 of 63 | 30 of 63 |

Both columns count attempts at the 21 answerable cases. Runs 1 and 2 used
earlier wording for seven keys, only one of them an answerable case. Runs 3 and 4
are the committed baseline.

Answers passed average 18 with a standard deviation of about 3, so a gain of a
few answers says nothing. Search does not call the chat model or the judge, and
its hits never moved.

In runs 3 and 4, refusals passed 24 of 24 and off-topic questions 9 of 9.

## Decision

For one run of three repeats against the baseline:

1. Search hits do not vary by chance, so any change in them is real. A case that
   loses a search hit is named and explained before merging, even if the total
   went up.
2. Answers passed count as better only at 27 of 63 or more, and as worse only at
   11 of 63 or fewer. From 12 to 26 the run says nothing either way. The limits are
   eight either side of 19, the average of the two baseline runs.
3. Refusals stay at 24 of 24 and off-topic at 9 of 9. A drop stops the merge until
   it is explained.
4. A change may merge on search hits alone if nothing else got worse by these
   rules.
5. When a change becomes the new baseline, work out these numbers again.

## Consequences

- A real change of fewer than eight answers either way will not count. Several
  small losses in a row could each pass unseen.
- Four runs are few, so the spread is a rough estimate.
- The numbers hold only for this question set, these models and three repeats.
  Adding cases or changing a model means measuring the spread again.
- CI cannot check any of this, because it cannot run evals. The person merging
  applies the rule.
- Revisit if search hits ever differ between two runs of the same code and data.
