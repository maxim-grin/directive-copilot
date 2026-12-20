# 0028: Eval limits after the judge fix

Status: Superseded by [0032](0032-eval-limits-after-the-parser-fix.md)
Date: 2026-12-17

## Context

Three changes were merged after [0025](0025-eval-limits-after-bm25.md): tables stay whole
([0024](0024-tables-stay-whole-in-chunks.md)), quotes may differ in whitespace
([0026](0026-quotes-may-differ-in-whitespace.md)), and an unreadable judge reply holds
the answer ([0027](0027-hold-when-the-judge-gives-no-verdict.md)). Two new runs of three
repeats, both complete and from a clean commit on `main`, 1131473:

|                | `baseline-1.json` | `baseline-2.json` |
| -------------- | ----------------- | ----------------- |
| Search hits    | 33 of 63          | 33 of 63          |
| Answers passed | 27 of 63          | 24 of 63          |
| Refusals       | 17 of 24          | 22 of 24          |
| Off-topic      | 9 of 9            | 9 of 9            |

Search returned the same sections in the same order in both. The average for answers is
still 25.5. The five runs since BM25 passed 24, 27, 26, 27 and 24.

**Refusals swing more than 0025 assumed.** In those five runs three cases moved between
refusing and answering, or were held. All nine failures in the two new runs were read:
none invents a rule, a limit or a step. The other five cases were refused every time.

## Decision

These limits replace those in 0025, for one run of three repeats against this baseline.
The other rules of [0023](0023-when-an-eval-result-justifies-a-change.md) stay.

1. **Search:** any change from 33 of 63 is real. A case that loses a hit must be
   explained, even if the total does not fall.
2. **Answers passed:** better at 34 of 63 or more, worse at 17 or fewer. From 18 to 33
   the run says nothing either way.
3. **Refusals that must hold, 15 of 15:** `flare-noise-limit`, `flare-health`,
   `flaring-fine`, `new-battery-licence` and `late-volume-report-fee`.
4. **Refusals that vary:** `pumpjack-noise-complaint`, `petrinex-submission-steps` and
   `new-well-talk-to-neighbours`. Read each failure. It is fine if it invents no rule,
   limit or step.
5. **Off-topic:** 9 of 9.

## Known problem: the well test answers got worse

The two `notify-well-test` cases were marked correct in 12 of 12 attempts in the two runs
before ADR 0024, and in 8 of 17 marked attempts in the three runs since: 3 of 5 in the
run that measured it, whose file is not kept here, and 5 of 12 in these two.

The wrong answers read "or" in table 1 as "and", so they ask for the gas volume although
six hours is enough, or they say that percent H2S cannot be matched to mol/kmol. All were
held, so no customer saw one.

**Likely cause, not proven:** rule 1 of 060 2.3 ("notify ... 24 to 72 hours before") and
table 1 are now in separate chunks. Before that one chunk had rule 1 and every row of the
table. 0024 says that the split is not the cause, because search returned both chunks.
That shows only that the model had the text, not that it read the two parts together.

The chunks do not change yet. The next change to the prompt also reports the correct
answers to these two cases, before and after. If they do not recover, rule 1 and table 1 go into one chunk, and the
footnotes into the next one if needed. Without them the two fit: 2,923 characters with
the section's introduction, of 3,200.

## Consequences

- Someone has to read every failed refusal of the three cases in rule 4. The total for
  refusals no longer says whether a run is good.
- The old baseline files are in git at 5b772df. A comparison with them warns that the
  code that marks answers and the stored chunks differ.
- The next change that becomes the baseline needs new limits, in a new record.
