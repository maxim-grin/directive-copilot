# 0035: Plain answers first

Status: Accepted
Date: 2026-12-22

## Context

Answers were written in the directives' own terms: long first paragraphs, units such as
mol/kmol and 10³ m³ up front, and sometimes "the directives don't say…". The design is in
`docs/superpowers/specs/2026-12-18-plain-answers-design.md`.

Four full runs of three repeats, on the ten-passages build and against the two baselines
of [0034](0034-eval-limits-after-ten-passages.md) (40 and 34 of 66 answers passed, 48 of
66 search hits, average 37):

| Commit | Prompt | Answers passed | Search | Fixed refusals (9 of 9 needed) | Off-topic refused by the app | Held |
| --- | --- | --- | --- | --- | --- | --- |
| cee2287 | first | 34 of 66 | 48 | 7 of 9 | 9 of 9 | 18 |
| 7b7e29d | restructured | 33 of 66 | 48 | 8 of 9 | 9 of 9 | 15 |
| 6ed6c3b | restructured, unchanged | 34 of 66 | 48 | 9 of 9 | 9 of 9 | 16 |
| 5b7e71f | restructured, one sentence added | 31 of 66 | 48 | 8 of 9 | 9 of 9 | 20 |

The baselines held 7 and 15 answers. The app refused all 9 off-topic questions in all
four runs. The first run scored 8 of 9 only because the eval judge marked one refusal
wrong; as 0034 says, that is read by hand, not counted as a fail.

- **Shape (first run).** The first paragraph was over 40 words in 7 answers, against 39
  and 34 in the baselines. Jargon in it was in 4, against 22 and 19. "The directives
  don't say…" was in none. 9 of the 12 professional answers passed, with their figures
  kept. The shape lines of the later runs are not reproduced here.
- **Fixed refusals, first prompt.** The 7 of 9 was `late-volume-report-fee` attempt 3,
  which got the off-topic apology because the off-topic test was too wide, and
  `flaring-fine` attempt 3, which was held. Separately, one `flare-health` answer was
  released saying "They do not answer whether…".
- **Restructured prompt.** Its NO ANSWER section limits the apology to questions outside
  oil and gas and forbids saying what the directives lack. In its first run one
  `flare-noise-limit` attempt said it could not find a noise limit and then added a
  paragraph on another rule. The same prompt scored 9 of 9 on the next run, so 8 of 9 is
  within what one prompt does from run to run.
- **One sentence added to NO ANSWER** (5b7e71f), to stop that paragraph: it scored 31 of
  66 and 8 of 9. It was reverted in 0209971.

## Decision

The prompt at 6ed6c3b is the prompt. It asks for a short answer of at most 40 words, a
blank line, then the details; it keeps jargon to the details, bans "Yes." and "No."
openings unless the question is yes or no, says nothing about local rules, and gives two
kinds of no answer: "I couldn't find … in the directives" for an on-topic question, and
a fixed apology naming Directives 017 and 060 for a question outside oil and gas.

Nothing checks the shape at run time. The eval summary reports it per level: answers
and refusals over 40 words, jargon in the short answer, and answers with details. The
web app shows the first paragraph in bold when details follow it.

0034's limits stay in force until two fresh runs on this build give new ones, in a new
record.

## Consequences

- Answers passed were 34, 33 and 34 on the same prompt family, under the baselines'
  average of 37 and above 0034's line of 29 for "worse". A small real drop in answers
  is possible; a width of 8 cannot show it.
- A run of this prompt can still score 8 of 9 on the fixed refusals.
- A sentence in NO ANSWER about related rules scored 31 on one run and was reverted.
  Another try needs more than one run.
- Every rule in the prompt has a test, and a new rule goes into the section it belongs
  to (see `CLAUDE.md`).
- The next change that becomes the baseline needs new limits, in a new record.
