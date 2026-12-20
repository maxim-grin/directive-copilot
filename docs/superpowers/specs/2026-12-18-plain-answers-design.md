# Plain answer first, details after

Status: Agreed. The baseline is ten passages ([0033](../../decisions/0033-ten-passages-go-to-the-model.md)).
Date: 2026-12-18

## Problem

Most people who ask are neighbours, not operators. They write about one site, as a
story. The answers are accurate, but often written for an operator:

- "We smell rotten eggs whenever the flare near our acreage is burning. Are there rules
  for flaring sour gas?" got correct quotes from 060 7.12 and 7.12.5, in terms of
  mol/kmol, dispersion modelling and AAAQOs. Nothing in it says what the smell means for
  the person or what they can do.
- "No, if it is routine flaring: ..." reads stiffly.
- Several answers still say "the directives don't say ...", which 0029 meant to stop.
- Two answers in the run behind 0033 opened with a stray "Yes." to a question that is not
  yes or no.

## What others do

Research notes, 2026-12-18. Links are in the PR description.

- Answering everyone the same way is the usual practice for public services. GOV.UK
  Chat, a RAG service over GOV.UK guidance, has no user types. It is told to write in
  GOV.UK style and returns structured JSON. Its prompts are private.
- GOV.UK's style rules apply to specialists too. Plain English is required for all
  content, including legal and technical content. The main point comes first and details
  follow, an "inverted pyramid".
- GOV.UK checks answers with a second model call after generation (output guardrails)
  and with people: subject experts, and example answers written by content designers.
- Detecting who is asking exists in research (legal RAG assistants that estimate
  expertise, PersonaRAG), but not as standard practice in public services.
- Giving the model an expert persona costs accuracy. A 2026 USC study (PRISM) found that
  expert persona prompts lowered MMLU accuracy, across six models, from 71.6% to as low
  as 66.3%, while improving style. This app depends on accuracy, so the model gets writing rules, not a
  character.

**Decision for this change: one way of answering, for everyone.** Detecting the audience
is not part of it. It is reconsidered only if professional answers get worse.

## Design

### 1. The shape of an answer

Every released answer has two parts:

- **A short answer:** one or two sentences, at most 40 words. It answers the question in
  everyday words and keeps the key number or condition.
- **Details:** exact figures, units, conditions, exceptions and section numbers, in the
  directive's terms, with technical terms explained once.

An "I couldn't find ..." answer is a short answer only, plus anything related that was
found, as today.

**Two kinds of "no answer".**

- **Off-topic** (not about measurement, flaring, incinerating or venting at all): a short
  apology, what the app covers (Directives 017 and 060) and one example question. Never
  "I couldn't find ... in the directives": the question was never about them. Proposed
  wording, for the owner to approve, with the example question changed only if it
  matches an eval question:

  > Sorry, I can't help with that. I answer questions about measuring, flaring,
  > incinerating and venting at Alberta oil and gas sites, using the AER's Directive 017
  > and Directive 060. For example: "What do I need to report when a well site flares
  > gas?"

- **On-topic, nothing found:** "I couldn't find ... in the directives", plus anything
  related that was found, as above.

The owner updates `expected_answer` of the three off-topic cases in `evals/cases.yaml`
before this change is measured.

**Cost.** The longer answers cost about 40 more output tokens each, which is negligible:
about $0.00002 at `chat`'s price, against $0.0006 an answer today. Example answers (section
3) add input tokens to every request, about $0.0001 per 1,000 tokens.

**Open question: one field or two?**

- **A, one field (recommended to start):** `Draft.answer` stays one string. The prompt
  asks for the short answer as the first paragraph, then a blank line, then the details.
  Nothing checks the first paragraph's length at run time; the eval report counts the
  ones over 40 words (section 4). The UI shows the first paragraph emphasised. No migration, and the reviewer's Edit stays one text box.
- **B, two fields:** `Draft` gets `summary` and `details`. The order is enforced by the
  schema, but it needs a migration, changes to the run page, the reviewer page and its
  Edit, and the judge input.

Start with A. Move to B only if the eval shows the model breaking the shape.

### 2. Writing rules in the prompt

Added to `SYSTEM_PROMPT`, replacing rules they overlap with:

- Plain words. Speak to the person asking ("you"), not "the licensee" or "the operator",
  unless the question is from an operator.
- Technical terms (mol/kmol, AAAQO, Lahee) only in the details, explained once.
- When a question names a place or company: these are AER rules that apply across
  Alberta. Local bylaws are not covered. Never claim there are no local rules.
- When the question is about a site the person lives near and a chunk names who to
  contact (the AER field centre, for example), say so.
- Never "the directives don't say"; only "I couldn't find ... in the directives".
- Do not open with "Yes." or "No." unless the question can be answered yes or no.

### 3. Example answers

Two or three example answers in the prompt, written by the owner, as GOV.UK's content
designers write example answers. They are not copies of eval cases: the questions and
answers must not appear in `evals/cases.yaml`. Claude Code proposes the topics; the owner
writes the text.

### 4. Checks in code

- Short answer: at most 40 words, checked in the eval report, for answers and for
  refusals separately. It is reported, not used to
  fail a run, until the first measurement shows what is normal.
- A small list of jargon that must not be in the short answer (mol/kmol, AAAQO,
  licensee, Lahee, 10³ m³ written without words), kept in the eval code, not in
  `cases.yaml`.
- The judge is unchanged: it checks the whole answer against the quotes.

## Measuring

One change at a time, against the two fresh baselines the owner runs on ten passages, not
0032. Their record sets the limits.

- `make eval` on the branch, run by the owner, compared with the new baselines and their
  limits: answers inside the new limits; search must not change from the baseline (48 of
  66 in the run behind 0033), since this change does not touch search; fixed refusals 9
  of 9; off-topic 9 of 9.
- The new report lines: short-answer length and jargon hits, per level, with answers and
  refusals reported separately.
- The owner reads the answers to the three neighbour questions in `evals/neighbours.yaml`
  and to every professional case. Professional answers must keep every figure and section.
- Then the 30 unseen questions, once.

If answers pass and professional answers keep their figures, it merges and becomes the
baseline, with a decision record that has the result.

## Out of scope

- Detecting who is asking, and different answer styles per audience.
- Changing search or the merge (that is #68).
- Changing the judge.

## Files likely to change

- `copilot/graph.py` (`SYSTEM_PROMPT`)
- `copilot/evals/` (report lines for short-answer length and jargon)
- `web/src/` (show the first paragraph emphasised on the run page)
- Tests for the above
- A decision record at merge, with the measured result
