# 0036: Eval limits after plain answers

Status: Accepted
Date: 2026-12-22

## Context

Plain answers ([0035](0035-plain-answers-first.md)) are on `main`, and 24 of the 33
questions were reworded. Two new runs of three repeats, both complete and from a clean
`main`, 6e1ebd6:

|                | `baseline-1.json` | `baseline-2.json` |
| -------------- | ----------------- | ----------------- |
| Search hits    | 48 of 66          | 48 of 66          |
| Answers passed | 37 of 66          | 33 of 66          |
| Refusals       | 19 of 24          | 18 of 24          |
| Off-topic      | 9 of 9            | 9 of 9            |
| Held           | 18                | 22                |
| Cost of a run  | $0.089            | $0.091            |

Because the questions changed, these scores do not compare with 0034's (40 and 34 of
66).

**Search.** Both runs retrieved the same sections for every attempt. The total stayed
at 48, but the cases changed: `flare-permission`, `battery-flare-reporting-approval` and
`gas-well-test-permit-time` are now found, and `flare-open-pit`,
`flare-distance-from-house` and `flare-warn-neighbours` are now missed.

**Answers.** The average is (37 + 33) / 2 = 35.

**Refusals that must hold.** `flare-noise-limit`, `flaring-fine` and
`new-battery-licence` refused in all 6 attempts of each, 9 of 9 per run.
`late-volume-report-fee` moves out of this group: it failed once in each run, saying it
could not find a fee and then adding another report's deadline.

**Failures read by hand.** Every failure was read, and none invents a rule, a limit or
a step.

**Off-topic.** The app refused all 9 in both runs.

## Decision

These limits replace those in [0034](0034-eval-limits-after-ten-passages.md), for one
run of three repeats against this baseline. The other rules of
[0023](0023-when-an-eval-result-justifies-a-change.md) stay.

1. **Search:** any change from 48 of 66 is real. A case that loses a hit must be
   explained, even if the total does not fall.
2. **Answers passed:** better at 43 of 66 or more (35 + 8), worse at 27 or fewer
   (35 − 8). From 28 to 42 the run says nothing either way. Within a few points of a
   line, run again before deciding.
3. **Refusals that must hold, 9 of 9:** `flare-noise-limit`, `flaring-fine` and
   `new-battery-licence`.
4. **Refusals that vary:** `flare-health`, `pumpjack-noise-complaint`,
   `petrinex-submission-steps`, `new-well-talk-to-neighbours` and
   `late-volume-report-fee`. Read each failure. It is fine if it invents no rule,
   limit or step.
5. **Off-topic:** the app refuses all 9. A run that scores fewer because the judge
   marked a refusal wrong is read by hand, not counted as a fail.

## Consequences

- Someone has to read every failed refusal of the five cases in rule 4, and every
  off-topic score below 9 of 9.
- The width of 8 comes from 0023. These two runs differ by 4, and 0034 saw a spread of
  10 on one build, so it is a floor, not a margin.
- The next change that becomes the baseline needs new limits, in a new record.
