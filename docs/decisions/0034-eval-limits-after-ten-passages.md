# 0034: Eval limits after ten passages

Status: Accepted
Date: 2026-12-20

## Context

Search now returns ten passages ([0033](0033-ten-passages-go-to-the-model.md)). Two new
runs of three repeats, both complete and from a clean `main`, 9e017f8, 33 cases, 22 of
them answerable:

|                | `baseline-1.json` | `baseline-2.json` |
| -------------- | ----------------- | ----------------- |
| Search hits    | 48 of 66          | 48 of 66          |
| Answers passed | 40 of 66          | 34 of 66          |
| Refusals       | 20 of 24          | 20 of 24          |
| Off-topic      | 8 of 9 (app: 9)   | 9 of 9            |
| Held           | 7                 | 15                |
| Cost of a run  | $0.075            | $0.077            |

0032's pair was 31 and 27 of 66, with 33 of 66 search hits.

**Search.** Both runs retrieved the same sections for every attempt, and so did the
ten-passages run behind 0033 (c4e83c0). Search is deterministic, so any change from
48 of 66 comes from the code or the corpus.

**Answers.** The average is (40 + 34) / 2 = 37. The same build scored 34, 40 and 44 in
three runs (the third is the one in 0033), so a spread of 10 between runs of one build
is possible. A single run within a few points of a line needs a second run before
anyone decides.

**Refusals that must hold.** `flare-noise-limit`, `flaring-fine` and
`late-volume-report-fee` refused in all 9 attempts of each run.

**Failures read by hand.** Every failure in both runs was read, and none invents a rule,
a limit or a step. The list of cases that vary is the same as in 0032.

**Off-topic.** The app refused all 9 attempts in both runs. Run 1 scores 8 of 9 only
because the eval judge marked `capital-of-alberta` attempt 2 wrong, with the same
input it marked right in attempts 1 and 3 (and in all three of run 2).

## Decision

These limits replace those in [0032](0032-eval-limits-after-the-parser-fix.md), for one
run of three repeats against this baseline. The other rules of
[0023](0023-when-an-eval-result-justifies-a-change.md) stay.

1. **Search:** any change from 48 of 66 is real. A case that loses a hit must be
   explained, even if the total does not fall.
2. **Answers passed:** better at 45 of 66 or more (37 + 8), worse at 29 or fewer
   (37 − 8). From 30 to 44 the run says nothing either way. Within a few points of a
   line, run again before deciding.
3. **Refusals that must hold, 9 of 9:** `flare-noise-limit`, `flaring-fine` and
   `late-volume-report-fee`.
4. **Refusals that vary:** `flare-health`, `new-battery-licence`,
   `pumpjack-noise-complaint`, `petrinex-submission-steps` and
   `new-well-talk-to-neighbours`. Read each failure. It is fine if it invents no rule,
   limit or step.
5. **Off-topic:** the app refuses all 9. A run that scores fewer because the judge
   marked a refusal wrong is read by hand, not counted as a fail.

## Consequences

- Someone has to read every failed refusal of the five cases in rule 4, and every
  off-topic score below 9 of 9.
- The width of 8 comes from 0023. These two runs differ by 6, and three runs of this
  build differ by 10, so it is a floor, not a margin.
- 0032's pair and this pair have the same marking code, cases and corpus (469 and 144
  chunks); only the code differs, six passages to ten. A comparison between them
  warns about nothing, and the difference is the change in 0033.
- The next change that becomes the baseline needs new limits, in a new record.
