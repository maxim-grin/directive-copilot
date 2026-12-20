# 0033: Ten passages go to the model

Status: Accepted
Date: 2026-12-20

## Context

Search left a needed section out of the first six passages in 33 of 66 attempts
([0032](0032-eval-limits-after-the-parser-fix.md)): 33 of 66 found. A search-only
test (no answers and no judge; see
`docs/superpowers/specs/2026-12-17-question-rewriting-design.md`) tried rewriting the question and a wider window.
Out of 66 attempts at the 22 eval questions with a section to find:

| Way | Found | Cases lost |
| --- | --- | --- |
| Today, 6 passages | 33 | |
| Rewrite only | 40 | 2 |
| Question and rewrites merged, 6 passages | 43 | 1 |
| Question and rewrites merged, 10 passages | 47 | 1 |
| **10 passages, no rewriting** | **48** | **0** |

Rewriting added a call, a prompt and an estimated 1 s, and found less than the wider window
alone. It is shelved; the spec has the result, and the saved rewrites are in
`evals/replay/rewrite-probe-rewrites.json`.

A full `make eval` of the change (commit `c4e83c0`, clean tree, complete run, three
repeats, against 0032):

| | 0032's runs | Ten passages |
| --- | --- | --- |
| Search hits | 33 of 66 | **48 of 66** |
| Answers passed | 31 and 27 of 66 | **44 of 66** |
| Refusals that must hold | 9 of 9 | 9 of 9 |
| Off-topic | 9 of 9 | 9 of 9 |
| Cost of a run | $0.061 | $0.078 |

- **Answers:** 44 is above 37, the line 0032 sets for "better". The run is one run.
- **Search:** 48 is what the search-only test predicted. 18 attempts still miss, all of
  six questions: `flare-legal`, `compare-volume-reporting`, `flare-permission`,
  `flare-can-i-refuse`, `battery-flare-reporting-approval` and
  `gas-well-test-permit-time`.
- **Cost:** $0.017 more over a run of 99 attempts, about $0.00017 an attempt, as
  estimated before the run ($0.00016 to $0.00019 from 1,600 to 1,900 more input
  tokens).
- **Quotes:** 5 quotes did not match their chunk. All 5 answers were held; none was
  released.
- **Failures read by hand (5):** none invents a rule, a limit or a step. The
  `pumpjack-noise-complaint` answer points to Directive 038. Two answers open with a
  stray "Yes.".

## Decision

Search returns 10 passages, not 6, and sends all of them to the model. `hybrid`'s
default `k` is 10. There is no question rewriting.

0032's limits stay in force until two fresh runs on this build give new ones, in a new
record. A comparison before then is against 0032's numbers, not against these.

## Consequences

- Each answer sends about 1,700 more input tokens, about 30% more cost a run.
- More text to quote from also means more room to be distracted: watch for answers that
  use a passage the question does not call for.
- The six questions search still misses (named above) may need rewriting, a merge change or
  different chunks. Rewriting is tested only on questions it has not seen: the 30
  unseen questions, once.
- The next prompt change should stop answers from opening with "Yes." when the
  question is not yes or no.
- The next change that becomes the baseline needs new limits, in a new record.
