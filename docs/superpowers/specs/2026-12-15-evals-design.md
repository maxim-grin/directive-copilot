# Evals: design

A hand-written question set and a runner that scores the real pipeline on it,
so every later change has a before and an after.

## Intent

The owner's claim is that a customer who has never seen the directives can
still get their answer. Nothing measures that today. The customer comes in
levels, raised over time: first a curious person using everyday words, then an
intern or new hire researching a topic for their company.

Planned changes (question rewriting, exact quoting, the parser's leftover line
breaks, answer wording, more sources) each get kept or dropped on these scores.

## Evidence

Run 30 on 0.7.1, "If a battery flares 2,000 m3 of gas in a month, which
reporting and approval steps apply?", took an hour to diagnose by hand:

- **Retrieval missed.** All six chunks came from Directive 017. No permit or
  notification section of Directive 060 was in the top 20. "When is a permit
  required for flaring?" puts 060 section 3.3.2 first.
- **The answer was wrong.** It said the directives do not state the approval
  steps. Directive 060 section 3.3.2 item 3 says permanent flares at batteries
  need no temporary permit within the limits of the facility licence.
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

## Anti-goals

- A score that looks good because questions were written to match the app.
  Level 1 questions stay as a newcomer typed them, with their own wording.
- A run that fills the review queue, uses up the hourly cap or writes to the
  app's database.
- One blended score that hides which part failed.

## Constraints

- The owner writes `evals/cases.yaml`. An agent suggests entries in chat or in
  this document and never edits the file; the hook enforces it.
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

The database URL and gateway key come from the environment. The other settings
(chat alias, embedding model name, dimension, query prefix, profile) must equal
the homelab app's, and `make eval` sets them: a missing `search_query: ` prefix
would lower retrieval scores without any error. The runner opens the database
read-only, so a mistake cannot write to it.

`make eval` runs `pytest -m eval` today and no test has that mark. It becomes
`python -m copilot.evals`, because the output is a report, not pass or fail.
The unused mark goes.

### What runs

The real `Pipeline`, with the app's retrieval, prompt, judge and threshold,
and two replacements it already accepts as parameters: an in-memory `RunStore`
and an in-memory checkpointer. The retriever is wrapped to record the chunks it
returned, since a run does not store them.

A case that raises is recorded as `failed` with its usage, and the run goes on.
A run where the gateway or database cannot be reached stops at once.

### A case

| Field | Meaning |
| --- | --- |
| `slug` | Unique name |
| `level` | `curious` or `newhire` |
| `question` | As typed |
| `expected_answer` | The key, in one to three sentences |
| `answerable` | `false` when the loaded directives state no answer |
| `missing_source` | Optional. The document that would answer it, e.g. `Directive 007`. Only with `answerable: false` |
| `must_include` | Facts the answer must state. An entry may be a list of accepted wordings |
| `must_not_include` | Wordings that make the answer wrong |
| `expected_sections` | What search must find, as `"060 3.3.2"`. An entry may be a list of which one is enough |
| `tags` | Free labels |

Sections carry the directive number because 017 and 060 share section numbers.
`PLAN.md`'s single `directive` field goes: some questions need both. An
answerable case needs at least one expected section. An invalid file stops the
run before any paid call and names the case and field.

### Scoring

Each check is reported on its own:

1. **Search:** the share of `expected_sections` entries among the retrieved
   chunks. A hit is all of them.
2. **Quotes:** every citation passes the app's own `citation_is_valid`.
3. **Facts:** every `must_include` present, no `must_not_include`. Case,
   whitespace and thousands separators are ignored.
4. **Correct:** the judge's probability that the answer agrees with
   `expected_answer`, at least 0.5. Asked for held answers too, so a right
   answer held for a bad quote shows as that.
5. **Outcome:** `answered`, `held`, `refused` or `failed`.

The app's own grade (supported, on topic, confidence) is recorded beside them.

A case **passes** when the customer would have got a right answer:

- `answerable: true`: outcome `answered`, facts and correct both hold. Search
  and quotes explain a failure; they do not decide a pass.
- `answerable: false`: outcome `refused`.

Cases with a `missing_source` are counted apart, as **coverage**: the share of
all cases the loaded sources can answer. They say which document to add next.

The same paid judge alias marks the answers and grades them live, so a blind
spot could hide twice. The fact checks are the independent half; the owner
reads every baseline answer once.

### Output

- **Terminal:** one row per case with the five checks, then totals per level:
  pass rate, search hit rate, outcomes, coverage, cost, median latency.
- **A JSON file** per run under `evals/results/`, gitignored except the
  baseline, which is committed. It holds each case's question, answer,
  citations, retrieved sections, checks, cost and latency, and what produced
  them: git commit and whether the tree was dirty, the case file's hash, model
  aliases, profile, and the directive editions, normalizer versions and chunk
  counts in the database. No URL, key or host.
- **A comparison** with an earlier file when one is given: per case, which
  checks changed. Cases whose content changed or that exist on one side only
  are listed and left out of the totals.

### Repeats

Model answers vary between runs, and a small set turns one changed answer into
several points. A repeat count (default 1) asks every case that many times and
reports passes out of that count. The baseline uses 3.

### Cost

About $0.0006 per answer plus one more judge call. Twenty cases three times is
roughly $0.05 to $0.10. The runner prints the number of cases and repeats before
it starts and the real cost at the end.

## Starter cases

Suggested keys for the owner to check against the PDFs and write into
`evals/cases.yaml`. Sections were read from the PDFs with 0.7.1's parser.
Questions 1 to 4 are the owner's, 5 to 7 were asked on 0.6.0.

| # | Level | Question | Suggested key | Sections |
| --- | --- | --- | --- | --- |
| 1 | curious | Is it even legal? (flare seen from the road) | Yes, flaring is allowed when done in accordance with Directive 060 | 060 2.5 |
| 2 | curious | Do they have a permission to do it? | Not every flare needs its own permit. Sour gas above 5% H2S generally does; permanent flares at licensed facilities do not, within the licence's limits | 060 3.3.1, 060 3.3.2 |
| 3 | curious | Are there any regulations or they can just pollute the environment without any restrictions? | There are rules: for example routine flaring must not give continuous or repeat black smoke, and above 900 m3/day a flare is not permitted within 500 m of a residence (gas not conserved, after 2020-01-01) | 060 7.2, 060 4.1 |
| 4 | curious | If I have concerns, where should I call or write an email? | The AER field centre, or 1-800-222-6514 outside business hours. The directive gives operators this number and gives the public no email address | 060 2.2 |
| 5 | newhire | If a battery flares 2,000 m3 of gas in a month, which reporting and approval steps apply? | Report it in Petrinex as flared. A permanent flare at a battery needs no temporary permit within the facility licence's limits | 060 6.1 or 017 4.3.3.1; 060 3.3.2 |
| 6 | newhire | Compare how Directive 017 and Directive 060 each require operators to report volumes, and explain why they differ. | Key to be written by the owner; the directives may not state the why | 017 4.3.3.1, 060 6.1 |
| 7 | newhire | What fine does the AER impose on an operator that exceeds its flaring limit? | `answerable: false`: no fine is stated; 060 section 1.2 points to the AER website for enforcement | none |

Question 1 says "it" and names no flare, and the app has no memory of earlier
questions. Asked alone it cannot be answered. The owner chooses the wording:
"I saw a gas flare burning from the road. Is it even legal?" is one option, and
questions 2 and 3 need the same treatment.

The set grows to about 20, most of them `curious`, with clear yes and no
questions as well as "it depends", and 3 or 4 with `answerable: false`.

## Documents the change must update

`PLAN.md` (Evaluation, the layout list), `README.md` (how to run), and a
decision record: evals run from a working tree against the cluster's data and
write nothing to the app's database.

## Left to the builder

File layout, report wording, how text is normalised for the fact checks, the
judge question's wording, how the read-only connection is enforced.

## Tests

With the fake model and judge:

- each check passes and fails for its own reason only;
- a held but correct answer shows as correct and held, and does not pass;
- a refusal passes an unanswerable case and fails an answerable one;
- a list entry is satisfied by any one of its members;
- `017 2.3` does not satisfy `060 2.3`;
- an invalid case file, the `chat-dev` alias or a `:free` model stops the run
  before any model call;
- a case that raises does not stop the run, and its cost is counted;
- the result file holds no URL or key;
- a comparison leaves out cases whose content changed.

By hand, when the owner asks: the baseline run, three repeats, on 0.7.1's
pipeline.
