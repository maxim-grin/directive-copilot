# 0018: The live judge returns a verdict, not a probability

Status: Accepted
Date: 2026-12-08

## Context

ADR 0002 makes confidence the judge's probability. The default judge asks the
`judge` alias a yes/no question and reads P(yes) from the first token's
logprobs, falling back to 0 or 1 when the provider sends none. Before the first
release it was run once against the real gateway (2026-12-08, a throwaway
script, not in the repo). The gateway's `/model/info` shows `judge` ->
`openrouter/anthropic/claude-haiku-5.5` (the homelab config pins it with
`reasoning_effort: low`), `chat` -> `openrouter/openai/gpt-6-luna`.

Measured on that alias:

- **No logprobs.** Every reply carried `logprobs: None` (probe and 8 graded
  calls), so every P(yes) was exactly 0 or 1 and confidence = min of two
  verdicts is 0 or 1.
- **No reasoning tokens** were spent (`reasoning_tokens: 0`); replies end
  `stop` after 3 to 4 tokens. A call costs about 1.2e-05 to 1.5e-05 USD
  (OpenRouter's `cost`), and takes a median of 0.5 to 0.6 s (max 0.82 s) over
  8 calls; a graded answer makes two calls.
- **The old wording was too strict.** "Is every claim in the answer supported by
  the cited text? Reply yes only if nothing in the answer goes beyond the cited
  text." said no to a correct one-line answer (0/5), so a short correct answer
  would have been held. Each cell below is yes-count of 5 on a synthetic passage
  ("must record the volume of gas flared at each site every month and keep the
  record for two years"), 3 wordings x 11 answers x 5 calls:

| answer | should be | old wording | "Does the cited text support the answer?" |
| --- | --- | --- | --- |
| terse, correct | yes | 0/5 | 5/5 |
| full sentence, correct | yes | 5/5 | 5/5 |
| verbatim, correct | yes | 5/5 | 5/5 |
| partial but true | yes | 5/5 | 5/5 |
| long paraphrase, correct | yes | 5/5 | 5/5 |
| harmless added sentence | yes | 4/5 | 5/5 |
| contradicted | no | 0/5 | 0/5 |
| unsupported detail | no | 0/5 | 0/5 |
| wrong number | no | 0/5 | 0/5 |
| wrong frequency | no | 0/5 | 0/5 |
| scope too wide | no | 0/5 | 0/5 |

A third wording ("only restates or summarizes") said no to nearly everything
and was dropped. These are 165 calls on one invented passage: evidence about the
wording, not a measure of accuracy on real directives.

## Decision

- `SUPPORTED_Q` is "Does the cited text support the answer?" (`copilot/grading.py`).
- The `judge` alias stays on Claude Haiku 5.5 for the first release. Its
  confidence is a verdict: 0 or 1, never a fraction. The threshold (0.5) then
  decides only between "the judge said yes to both questions" and "it said no to
  one", so any single "no" holds the answer for review.
- Nothing in the app may present that number as a calibrated probability.

## Consequences

- The queue page shows confidence as 0.000 or 1.000 for now. That is accurate,
  and it is not a probability; the eval set (milestone 5) is where calibration is
  measured, and where the wording's leniency on real AER text is tested.
- Getting a real probability needs a different judge model that returns
  logprobs through the gateway, or several samples per question with the share
  of yes as P(yes) (three to five calls instead of one, at cents). Either is a
  follow-up decided with eval results; the decision judge in PLAN.md step 7
  returns a probability by design.
- The wording is a measured choice on synthetic text. If the eval set shows it
  passes unsupported answers on real directives, this record is superseded.
