# 0032: Eval limits after the parser fix

Status: Superseded by [0034](0034-eval-limits-after-ten-passages.md)
Date: 2026-12-18

## Context

Three changes were merged after [0028](0028-eval-limits-after-the-judge-fix.md): answers
say what was not found ([0029](0029-answers-say-what-was-not-found.md)), a judge
verdict is read in Markdown or on the last line ([0031](0031-read-a-verdict-in-markdown-or-on-the-last-line.md)),
and the case `gas-well-test-permit-time` was added, so the set is 33 cases, 22 of them
answerable. Two new runs of three repeats, both complete and from a clean commit on
`main`, 6d15446:

|                | `baseline-1.json` | `baseline-2.json` |
| -------------- | ----------------- | ----------------- |
| Search hits    | 33 of 66          | 33 of 66          |
| Answers passed | 31 of 66          | 27 of 66          |
| Refusals       | 18 of 24          | 17 of 24          |
| Off-topic      | 9 of 9            | 9 of 9            |

0028's pair was 27 and 24 of 63.

**Search.** Both runs retrieved the same sections in the same order, as before. The new
case finds 060 3.3.1 in all 6 attempts but never the 060 3.2 chunk with "72 hours", so
it fails 6 of 6. That is a search miss, not a wording problem.

**Answers.** The average is (31 + 27) / 2 = 29, against 25.5 in 0028. The spread of the
two runs is a standard deviation of 2.8, the same as the "about 3" behind
[0023](0023-when-an-eval-result-justifies-a-change.md), so its width of 8 either side of
the average still holds.

**Refusals.** `flare-noise-limit`, `flaring-fine` and `late-volume-report-fee` refused
in all 9 attempts of each run. `flare-health` was held once in run 1, and
`new-battery-licence` was answered once in run 2: it explained the site-specific
approval, then said it could not find the licence part, and invented nothing. All
failures in both runs were read, and none invents a rule, a limit or a step.

Several answers still say "the directives don't say…", despite 0029.

## Decision

These limits replace those in 0028, for one run of three repeats against this baseline.
The other rules of 0023 stay.

1. **Search:** any change from 33 of 66 is real. A case that loses a hit must be
   explained, even if the total does not fall. `gas-well-test-permit-time` is a known
   miss.
2. **Answers passed:** better at 37 of 66 or more (29 + 8), worse at 21 or fewer
   (29 − 8). From 22 to 36 the run says nothing either way.
3. **Refusals that must hold, 9 of 9:** `flare-noise-limit`, `flaring-fine` and
   `late-volume-report-fee`.
4. **Refusals that vary:** `flare-health`, `new-battery-licence`,
   `pumpjack-noise-complaint`, `petrinex-submission-steps` and
   `new-well-talk-to-neighbours`. Read each failure. It is fine if it invents no rule,
   limit or step.
5. **Off-topic:** 9 of 9.

## Closed: the well test answers

0028 recorded that `notify-well-test` was marked correct in 5 of 12 attempts, and
suspected the split of rule 1 and table 1 into two chunks. In these two runs it is
correct in 10 of 12 (5 of 6 for each of the two cases). The chunks stay as they are.

## Consequences

- Someone has to read every failed refusal of the five cases in rule 4. The total for
  refusals does not say whether a run is good.
- 0028's pair is in git at 8f426bf, and the pair before it at 5b772df. A comparison
  with them warns that the code that marks answers and the stored chunks differ.
- The next change to the prompt should stop answers from saying "the directives don't
  say…".
- The next change that becomes the baseline needs new limits, in a new record.
