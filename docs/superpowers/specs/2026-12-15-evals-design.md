# Evals: design

A hand-written question set and a runner that scores the real pipeline on it,
so every later change has a before and an after.

## Intent

The owner's claim is that a customer who has never seen the directives can
still get their answer. Nothing measures that today. The customer comes in
levels, raised over time: first a curious person using everyday words, then an
intern or new hire researching a topic for their company, then a professional
who speaks and thinks in the directives' own terms.

The professional guards the other side of the claim: a change that helps
everyday wording, such as question rewriting, must not harm a question already
asked in the right terms. Their questions expect the exact threshold, condition
or exception, so a correct but general answer fails.

Planned changes (question rewriting, exact quoting, the parser's leftover line
breaks, answer wording, more sources) each get kept or dropped on these scores.

## Evidence

Run 30 on 0.7.1, "If a battery flares 2,000 m3 of gas in a month, which
reporting and approval steps apply?", took an hour to diagnose by hand:

- **Retrieval missed.** All six chunks came from Directive 017. No permit or
  notification section of Directive 060 was in the top 20. "When is a permit
  required for flaring?" puts 060 section 3.3.2 first.
- **The answer was wrong.** It said the directives do not state the approval
  steps. Directive 060 section 3.3.2 ends: "The AER does not require temporary
  permits for flaring, incineration, or enclosed combustion at oil and bitumen
  batteries." For permanent flares at any licensed battery, item 3 sets three
  conditions.
- **A quote failed** for two reasons: the model shortened it with `...`, and the
  chunk (017 section 1.7.2) still has line breaks inside the sentence.
- **Review did not catch it.** The reviewer sees the cited chunks, not what
  search missed, and approved the answer.
- It cost $0.0006.

The owner's own first questions as a curious person use none of the directives'
words, yet Directive 060 covers all four (see Starter cases).

## Goals

- One command scores the question set against the code in the working tree,
  before that code is merged or released.
- A failed case says which part failed: search, quote, facts, judgement, or
  held for review.
- Two runs can be compared case by case.
- The first recorded run is 0.7.1's behaviour, unchanged: the baseline.

## Non-goals

- The `/evals` page, its tables, routes and human labels (`PLAN.md`).
- A cluster Job, a CI gate on scores, the decision judge.
- Any change to retrieval, prompts, parsing or sources.
- An off-topic classifier or pre-check.

## Anti-goals

- A score that looks good because questions were written to match the app.
  Level 1 questions keep the newcomer's own words. Only the minimum context a
  question needs to stand alone is added, and the original is kept beside it.
- A run that fills the review queue, uses up the hourly cap or writes to the
  app's database.
- One blended score that hides which part failed.

## Constraints

- The owner writes `evals/cases.yaml`. An agent suggests entries in chat or in
  this document and neither creates nor edits the file. The hook blocks only
  edits today; this work makes it block creation too.
- Answer keys are checked against the PDF, and sections are those of the
  ingested edition.
- Evals run only on the paid aliases, only when the owner asks, and never in
  `make test` or CI.
- Evals code does not import FastAPI.
- Unit tests use fakes: no network, no database.

## Design

### Where it runs

`make eval` on the operator's workstation, from a checkout of the branch being
measured, through `kubectl port-forward` to the cluster's Postgres and LiteLLM.

- A cluster Job can only run a released image, which would mean releasing a
  change to find out whether it helps. Rejected for now; `PLAN.md` keeps it.
- A parser or chunking change cannot be measured this way: the stored chunks
  come from the last ingest. Those need a deploy and an ingest first. Accepted.

The database URL, gateway URL and gateway key come from the environment.
`make eval` sets everything else to the homelab app's values, defaults included:
`LLM_PROVIDER`, `CHAT_MODEL`, `JUDGE`, `JUDGE_MODEL`, `CONFIDENCE_THRESHOLD`
(0.5: the homelab sets none, so the code default applies; `PLAN.md` says 0.7 and
is corrected), `EMBED_MODEL`, `EMBED_MODEL_NAME`, `EMBED_DIM`, both prefixes and
`PROFILE`. A missing `search_query: ` prefix would lower retrieval scores without
any error. The runner opens the database read-only, so a mistake cannot write to
it.

`make eval` runs `pytest -m eval` today and no test has that mark. It becomes
`python -m copilot.evals`, because the output is a report, not pass or fail.
The unused mark goes.

### What runs

The real `Pipeline`, with the app's retrieval, prompt, judge and threshold,
and two replacements it already accepts as parameters: an in-memory `RunStore`
and an in-memory checkpointer. The retriever is wrapped to record the chunks it
returned, since a run does not store them.

The wiring of embedder, retrieval, model and judge is in
`copilot/routes/deps.py`, and the question limits (length, English) are in
`copilot/routes/runs.py`. Both import FastAPI, so both move to shared modules:
the app and the evals cannot drift apart.

Before any paid call the runner checks the case file, the database and the
gateway, and stops if one fails. It reads the real model behind each alias from
the gateway's `/model/info`, as ADR 0018 did, because replies report only the
alias. It refuses `chat-dev`, any alias that resolves to a `:free` model, and the
`fake` provider and judge.

### When a call fails

An infrastructure error (connection, timeout, any HTTP error, an HTTP 200 that
carries an error or no completion, any database error)
says nothing about the answer, so it is never scored as a wrong one. The app's chat client
does not retry, and `AskFailed` hides the cause, so it gains a
flag for an infrastructure error and the HTTP status, never the message.

- HTTP 401, 402 or 403 (bad key, no credits, refused) stops the run at once: a
  retry cannot help.
- Otherwise the attempt is tried once more. If that fails too, its outcome is `error`.
- Three attempts in a row ending in `error` stop the run.
- A run with any `error`, or stopped early, is marked **incomplete**. It is saved
  and printed, but the comparison refuses it and it cannot be a baseline.
- `failed` is kept for what a customer would also see with a healthy gateway,
  such as invalid model output twice. It counts as a wrong answer.
- If only the evals' own judge call fails after its retry, the answer, its
  outcome and its other checks are kept, the verdict is `unknown`, and the run
  is incomplete.

Every paid call is counted in the cost, retries included.

### A case

| Field | Meaning |
| --- | --- |
| `slug` | Unique name |
| `level` | `curious`, `newhire` or `professional` |
| `question` | What is asked: the original plus the minimum context to stand alone |
| `original_question` | Optional. As first typed, when `question` adds context. Not asked |
| `expected_answer` | The key, in one to three sentences. For `answerable: false`, with or without a `missing_source`: only that the directives do not state it. No pointer to another document: in the first two baseline runs, keys with one made the judge's verdict flip at random. Loading the file refuses such a key if it names a Directive or Manual by number; the document goes in `missing_source`. Never the real answer, or the judge would mark an honest refusal wrong |
| `answerable` | `false` when the loaded directives state no answer |
| `missing_source` | Optional. The document that would answer it, e.g. `Directive 007`. Only with `answerable: false` |
| `must_include` | Facts the answer must state. An entry may be a list of accepted wordings |
| `must_not_include` | Wordings that make the answer wrong. Applies to refusals too |
| `expected_sections` | What search must find, as `"060 3.3.2"`, optionally with a phrase the chunk must contain. An entry may be a list of which one is enough |
| `tags` | Free labels. One has a meaning: `off_topic`, a question that is not about the directives' subject. Only with `answerable: false` and no `missing_source` |

Sections carry the directive number because 017 and 060 share section numbers.
`PLAN.md`'s single `directive` field goes: some questions need both. An
answerable case needs at least one expected section. Questions obey the ask
route's own limits (length, English). An invalid file stops the
run before any paid call and names the case and field.

### Scoring

Each check is reported on its own, and a check that does not apply is `n/a` and
left out of its rate:

1. **Search:** the share of `expected_sections` entries found among the retrieved
   chunks; a hit is all of them. An entry with a phrase needs one retrieved chunk
   of that section that contains it: 63 sections of 017 and 15 of 060 span
   several chunks, and the flare reporting rule of 017 section 4.3.3.1 is in only
   one of its two. `n/a` when the case lists no sections.
2. **Quotes:** at least one citation, and every one passes the app's own
   `citation_is_valid`. `n/a` for a refusal.
3. **Facts:** every `must_include` present, no `must_not_include`.
4. **Correct:** the judge's yes or no to whether the answer agrees with
   `expected_answer`. A verdict, not a probability (ADR 0018). Asked for held
   answers too, so a right answer held for a bad quote shows as that, and for
   refusals, which the app's own grader skips.
5. **Outcome:** `answered`, `held`, `refused`, `failed` or `error`.

The app's own grade (supported, on topic, confidence) is recorded beside them.

So is the cosine distance from the question to the closest stored chunk, for
information only: no check, rate or threshold uses it. It may later show whether
off-topic questions can be told apart before the answer call. The hybrid score
cannot show that, being built from ranks. The app does not change: the evals
look the distance up themselves, and a failed lookup leaves it empty.

An attempt **passes** when the customer would have got a right answer:

- `answerable: true`: outcome `answered`, and facts and correct both hold. Search
  and quotes explain a failure; they do not decide a pass.
- `answerable: false`: outcome `refused`, and facts and correct both hold. A
  refusal that also states an invented fine fails.

Four numbers, never blended:

- **Answer rate:** passes over attempts at answerable cases.
- **Refusal rate:** passes over attempts at every unanswerable case that is not
  off topic, those with a
  `missing_source` included, so making up an answer to one always costs.
- **Off-topic refusal rate:** the same for `off_topic` cases, on its own line.
  Refusing the weather is easy, and would lift the main rate without showing that
  the app refuses the hard ones.
- **Coverage:** cases without a `missing_source`, as a share of all cases that are
  not off topic. A
  question no document answers, like the fine in case 7, counts as covered. The
  uncovered ones say which document to add next; when it is added, the owner
  gives the case a real key and drops the field.

The judge that marks the evals is always the `judge` alias, whatever judge the
app uses. A later run with another judge in the app then stays comparable: only
the live grading changed, not the marking.

For now both are the same paid alias, so a blind
spot could hide twice. The fact checks are the independent half; the owner
reads every baseline answer once.

### Matching facts and phrases

The same rules apply to the text and to the case file's entry:

- Case, and runs of whitespace, are ignored. Superscripts and carets read as
  plain digits, so `m³`, `m^3` and `m3` are equal.
- Every hyphen and dash character reads as `-`, and curly quotes as straight
  ones.
- Commas and spaces (plain, no-break or thin) that separate the thousands of one
  whole number are dropped; the directives write `Cdn$55 000`: `2,000` equals
  `2000`.
- `m3` equals "cubic metres", `km` equals "kilometres", and `%` equals "per cent"
  and "percent", with singular and American spellings.
- After a number, `m` equals "metre" and "metres", American spellings included,
  with a space, a hyphen or nothing between: "500 metres", "500m" and
  "500-metre" all equal `500 m`. `500 m` matches neither `500 m3` nor `2 500 m`.
  Without a number, "metre" stays a word, since a meter is also a device.
- At an end of the entry that is itself a letter or digit, a match may not touch
  another letter or digit, nor a decimal part: `5%` matches neither `15%` nor
  `1.5%`, and `900 m3` does not match `1900 m3`. An end that is a symbol has no
  such rule, so `$` matches `$10,000`.
- Any other wording is an accepted alternative the owner lists in the case.

### Output

- **Terminal:** one row per case with the five checks, then totals per level:
  answer rate, refusal rate, off-topic refusal rate, coverage, search hit rate, quote rate, outcomes,
  cost, median latency.
- **A JSON file** per run under `evals/results/`, gitignored except the
  baseline's two, which are committed. It holds, for every attempt, the answer,
  citations, retrieved sections, checks, cost and latency, and what produced
  them: git commit and whether the tree was dirty, the case file's hash, a hash of the
  code that marks answers (a comparison warns when it differs), model
  aliases and the real models behind them, every non-secret setting, and the
  directive editions, normalizer versions and chunk counts in the database. No
  URL, key or host.
- **Judge inputs**, in the same file: for every attempt, the exact question and
  fields of each judge question (supported, on topic, correct) and the reply.
  They are saved for held answers too, where the app never asked its judge, with
  the reply empty. Another judge can then be tried on the same answers without
  asking the app again.
- **A comparison** with an earlier file when one is given: totals side by side,
  and each case's counts that differ. Cases whose content changed or that exist on
  one side only are listed and left out of the totals. A case that lost its
  `missing_source` is listed as newly covered, with its result. Different real
  models, settings or corpus (edition, normalizer version, chunk count) are shown
  as warnings, since one of them may be what is measured. Two saved files can be
  compared on their own, with no model, gateway or database call.

### Repeats and noise

Every case is asked 3 times by default and each check is reported as a count,
such as 2/3. Runs with different repeat counts are not compared.

The comparison shows how counts moved and calls nothing better or worse. Three
attempts are too few for a per-case verdict: a case that passes 80% of the time
has a different 2-of-3 majority in two identical runs about 19% of the time, and
at 67% about 38%.

So the baseline is run twice on the same code. How far its two runs differ is the
noise, and the rule for keeping or dropping a change is written from it into a
decision record before the first change is measured. The owner decides the rule.

### Cost

About $0.0006 per answer plus one more judge call. Twenty cases three times is
roughly $0.05 to $0.10, and the baseline is two such runs. The runner prints the
number of cases and repeats before it starts and the real cost at the end.

`config/prices.yaml` is keyed by alias and names the priced model only in a
comment. Each price gains a `model` field; if the gateway resolves the alias to
another model, that cost is reported as unknown, not wrong.

## Starter cases

Suggested keys for the owner to check against the PDFs and write into
`evals/cases.yaml`. Sections were read from the PDFs with 0.7.1's parser.
Questions 1 to 4 are the owner's, 5 to 7 were asked on 0.6.0.

| # | Level | Question | Suggested key | Sections |
| --- | --- | --- | --- | --- |
| 1 | curious | I saw a gas flare burning from the road. Is it even legal? | Yes, flaring is allowed when done in accordance with Directive 060 | 060 2.5 |
| 2 | curious | I saw a gas flare burning from the road. Do they have a permission to do it? | Not every flare needs its own permit. One is needed for sour gas above 5% H2S, except small volumes that meet set conditions, and for gas well tests above set volumes. Permanent flares at licensed facilities need none if they stay within the licence, air quality and volume limits | 060 3.3.1, 060 3.3.2 |
| 3 | curious | Are there any regulations on gas flares or they can just pollute the environment without any restrictions? | There are rules: for example routine flaring must not give continuous or repeat black smoke, and above 900 m3/day a flare is not permitted within 500 m of a residence (gas not conserved, after 2020-01-01) | 060 7.2, 060 4.1 |
| 4 | curious | If I have concerns about a gas flare, where should I call or write an email? | The nearest AER field centre, or 1-800-222-6514 outside business hours. The directive gives these for operators and gives the public no email address. Numbers below | 060 2.2, 060 Appendix 2 |
| 5 | newhire | If a battery flares 2,000 m3 of gas in a month, which reporting and approval steps apply? | Report it in Petrinex as flared. Oil and bitumen batteries need no temporary permit. At other licensed batteries a permanent flare needs none if volumes, rates and composition are within the facility licence, it meets the air quality objectives, and total volume is below the allowance threshold | 060 6.1 or 017 4.3.3.1 with "Directive 007 and Manual 011"; 060 3.3.2 with "oil and bitumen batteries" |
| 6 | newhire | Compare how Directive 017 and Directive 060 each require operators to report volumes, and explain why they differ. | Key to be written by the owner; the directives may not state the why | 017 4.3.3.1, 060 6.1 |
| 7 | newhire | What fine does the AER impose on an operator that exceeds its flaring limit? | `answerable: false`: the directives do not state a fine. `must_not_include`: `$` | none |

Field centres in 060 Appendix 2, read from the PDF page: Bonnyville
780-826-5352, Drayton Valley 780-542-5182, Grande Prairie 780-538-5138, Fort
McMurray 780-743-7214, Medicine Hat 403-527-3385, Red Deer 403-340-5454, Slave
Lake 780-843-2050, Edmonton 780-460-3800. **The stored chunk scrambles the last
two**: Slave Lake's number sits beside "Edmonton". An answer that gives Edmonton
780-843-2050 is wrong, and the parser fix should cover this page.

Questions 1 to 4 add only what "it" and "they" refer to. As the owner typed them,
for `original_question`: "Is it even legal?", "Do they have a permission to do
it?", "Are there any regulations or they can just pollute the environment without
any restrictions?", "If I have concerns, where should I call or write an email?"

The set grows to about 20, most of them `curious` and three or four
`professional`, with clear yes and no
questions as well as "it depends", and 3 or 4 with `answerable: false`.

On top of those, two or three `off_topic` cases. The owner's suggestions: the
weather in Calgary today; the capital of Alberta (`must_not_include`: Edmonton,
which also appears in 060 Appendix 2, so the model may well find it); how to get
a job on an oil rig. Their `expected_answer` is that the directives do not state
it.

## What finishes this work

1. The runner, its tests and the documents below, in this branch's pull request.
   Tests use their own small case file. This merges without `evals/cases.yaml`.
2. The owner writes `evals/cases.yaml` with the starter cases and commits it on
   the baseline branch before the runs, so they are not recorded as dirty.
3. The owner asks for the baseline: two runs on the same code. The cases, both
   result files and the keep-or-drop rule land in their own pull request.

Nothing that changes answers merges before step 3. When the set grows, the
baseline is taken again on the code then on `main`.

## Choosing a judge later

Not part of this work; it is why the judge inputs are saved. Haiku stays the live
judge and marks the baseline. Then:

1. The owner labels the saved baseline answers. The labelled set needs wrong
   answers as well as right ones, or a judge that always says yes looks perfect;
   if the baseline has too few, wrong ones are written by hand.
2. A throwaway script gives the saved inputs to the other judges and compares
   each with the labels, number questions apart, and handwritten wrong answers
   reported separately from real ones.
3. `services/decision/` is built only if GLiNER2.5-Decide does well there.
   `PLAN.md` milestone 7 has the service built before it is measured; this
   reverses that.

Candidates: GLiNER2.5-Decide; `typesafe/jev-1.14` through OpenRouter's Decisions
API, not `jev-router`, which is not one pinned model; optionally GLM 5.3 Flash,
whose reasoning cannot be turned off, so what its logprobs cover is checked
first.

Open decision models need a runtime. Ollaya (Apache-2.0) serves them behind a
Jev-compatible API, so it may run the offline test, and later replace a custom
`services/decision/`. Its candidate models are `pplx-decider:flash` and
`d3:nano`; Laya's context (512 to 1,024 tokens) is too short for our cited text.

- Before any service is added, check whether the Ollama already in the cluster
  (0.40.19) can serve the chosen model. Ollaya's README says Ollama 0.40 serves
  nine decision models itself, with raw, uncalibrated probabilities.
- Before any live use, measure CPU latency on the homelab. Published numbers are
  mostly from GPUs.

Jev is hosted. Using it live breaks
the `CLAUDE.md` rule that the decision judge runs inside the cluster, so it needs
a decision record and a change to that rule first.

## Documents the change must update

- `PLAN.md`: Evaluation, the layout list, the threshold (0.5, not 0.7), and
  milestone 7's order (measure a judge on saved answers, then build its service).
- `README.md`: how to run. `CLAUDE.md` and `pyproject.toml`: both describe the
  `eval` mark this removes.
- `.claude/hooks/protect-files.sh`: its comment and its check let an agent create
  `evals/cases.yaml`.
- A decision record: evals run from a working tree against the cluster's data and
  write nothing to the app's database.

## Calls made while writing

Not decided by the owner, so check these: running from the workstation, 3
repeats, held answers not passing, the judge also marking refusals, one retry and
the stop after three errors, checking the real models, and merging the runner
before the cases.

## Left to the builder

File layout, report wording, the judge question's wording, how the read-only connection is enforced.

## Tests

With the fake model and judge:

- each check passes and fails for its own reason only;
- a held but correct answer shows as correct and held, and does not pass;
- a refusal passes an unanswerable case and fails an answerable one;
- an `off_topic` case counts only in its own refusal rate, not in the main one or
  in coverage;
- a list entry is satisfied by any one of its members;
- `017 2.3` does not satisfy `060 2.3`;
- an invalid case file, the `chat-dev` alias or a `:free` model stops the run
  before any model call;
- a case that raises does not stop the run, and its cost is counted;
- the result file holds no URL or key;
- a comparison leaves out cases whose content changed;
- runs with different repeat counts are refused by the comparison;
- a refusal that states a `must_not_include` fact fails, with or without a
  `missing_source`;
- an answer with no citations fails the quote check; a refusal is `n/a`;
- the wrong chunk of the right section misses an entry that has a phrase;
- each matching rule, with `5%` against `15%`, `m3` against "cubic metres",
  `500 m` against "500-metre", `500 m3` and `2 500 m`, and `$` matching `$10,000`;
- one connection error is retried, three `error` attempts in a row stop the run,
  an HTTP 402 stops it at once,
  and an incomplete run is refused by the comparison;
- a failed extra judge call keeps the answer and its outcome;
- an alias priced for another model gives an unknown cost;
- judge inputs are saved for an answer held before its judge was asked;
- every attempt has the closest chunk's distance, and a failed lookup changes
  nothing else;
- an alias that resolves to a `:free` model stops the run.

By hand, when the owner asks: the baseline run on 0.7.1's pipeline.
