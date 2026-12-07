# Grading: design

A grade node sits between `answer` and `respond`. It checks every citation in
code, asks a judge two questions, and turns the answer into a confidence. An
answer below `CONFIDENCE_THRESHOLD` is held as `pending_review` and is not
released. Interrupt, resume and the review queue come in later PRs.

## Intent

The demo claims answers come only from retrieved chunks and that confidence is
the judge's probability, never the model's own. Today nothing checks either.

## Evidence

No judge numbers exist yet. The `judge` alias was not reachable from the dev
machine, so latency and logprobs support are **unmeasured**; `LLMJudge` copes
with both outcomes (below). Measure on the cluster after merge and set
`CONFIDENCE_THRESHOLD` from it.

Read from the code, 2026-12-06:

- `runs.grade jsonb` exists (migration 0004); `RunStore.finish` cannot set it.
- `runs.status` already allows `pending_review`; no migration needed.
- `UsageTracker(prices, node, kind)` labels rows, so judge calls can be
  recorded as `node=judge, kind=judge`.

## Goals

- Deterministic citation checks, before any judge call.
- `Judge` protocol and `Decision`, as in PLAN.md; `LLMJudge` and a fake.
- Grade stored on the run; judge usage stored with the run.
- Low confidence ends the run `pending_review` with `final_answer` null.

## Non-goals

- `interrupt()`, checkpointer, `reviews` table, review routes, review page.
- Customer-facing text for held runs, notifications, expiry (all PR 2 or 3).
- `DecisionJudge`, eval runner, tuning the threshold.

PR 1 and PR 2 must ship in one release: until PR 2, a held run has no way out.

## Approaches

- **Grade as a node, judge injected into `Pipeline` (chosen).** Same wiring as
  `retrieve` and `model`; the graph test uses a fake judge.
- **Grade inside `respond`.** Fewer lines, but PR 2 needs a node boundary to
  put `interrupt()` after, so it would be split then.
- **Low confidence still `answered` in this PR.** Deployable alone but
  releases unreviewed answers and leaves the threshold untested. Rejected.

## Design

Grade order, first match wins:

1. `answerable: false`: confidence 1, no judge call, citations unchecked.
   A refusal uses no sources, and refusing is the correct behaviour.
2. Any citation whose `chunk_id` was not retrieved, or whose `quote` is not an
   exact substring of that chunk's text: confidence 0, no judge call.
3. Otherwise two judge calls: `supported` (answer fully supported by the
   cited text) and `on_topic` (answer addresses the question).
   `confidence = min(supported, on_topic)`.

A draft that is `answerable: true` with no citations fails check 1 (confidence
0): an answer must cite something.

`Judge.decide(question, fields) -> Decision(p_yes, reason)`, `name: str`.
`LLMJudge` calls the `judge` alias through the gateway, low reasoning effort,
and asks for logprobs. If the provider returns them, `p_yes` is the yes/no
token probability; if not, 0 or 1 from the verdict. Which one happens on the
cluster is the first thing to measure.

Stored in `runs.grade`: `{checks_ok, supported, on_topic, confidence, judge,
threshold}`. `RunStore.finish` gains a `grade` argument. Confidence at or
above the threshold ends `answered`; below it ends `pending_review` with
`final_answer` null (the draft stays in `draft`).

Settings: `JUDGE=llm|fake` (default `llm`), `JUDGE_MODEL=judge`,
`CONFIDENCE_THRESHOLD=0.5`. The 0.5 default is a guess pending measurement.

`/api/ask` and the run page treat `pending_review` as a status with no answer;
the exact customer text is PR 2's.

## Constraints

- The graph and judge code never import FastAPI.
- Models only through the `judge` alias; no provider SDK or URL.
- The question is hostile input (the friendly-english spec hands this to
  grading). The `supported` call never receives it: only the answer and the
  cited text. The `on_topic` call receives it as a JSON-quoted string, never
  as instructions. Non-English questions are refused before grading.
- Judge cost is stored at write time with the run's usage rows.

## Left to the builder

Judge prompt wording; where judge usage rows are collected (own tracker
merged into the run's rows); whether `on_topic` and `supported` run in one
call or two (two is the default here, simpler to read).

## Tests

Unit, fake judge, no network: forged `chunk_id` zeroes confidence;
`test_quote_missing_from_chunk_zeroes_confidence`; refusal skips the judge;
confidence is the min of both; below threshold ends `pending_review` with no
final answer; at or above ends `answered`; grade and judge usage are stored.
`LLMJudge` parsing is tested against a fake gateway response, with and
without logprobs.
