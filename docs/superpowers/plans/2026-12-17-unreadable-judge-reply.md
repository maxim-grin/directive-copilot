# Hold On An Unreadable Judge Reply Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** When the judge replies with neither yes nor no, the answer waits for a reviewer instead of failing.

**Architecture:** The judge raises its own kind of `JudgeError` for an unreadable reply. `grade` turns that into a held grade, so the graph, the store and the review queue need no change. Every other judge error still fails the run.

**Tech Stack:** Python 3.12, pytest, TypeScript. No new dependency.

**Spec:** part 1 of `docs/superpowers/specs/2026-12-17-live-judge-design.md`, on branch `feat/live-judge` (#61). Part 2 is not in this plan.

## Global Constraints

- No retry: one unreadable reply holds the answer.
- An outage (an error, a timeout, a refused key) still fails the run.
- The reply's text is never logged, stored or put in an error: it can quote the question.
- The verdict that is missing is stored as `None`, and confidence is 0. Every paid call keeps its usage row.
- The evals' marker behaves as now: one more try, then the attempt stays unmarked and the run is incomplete.
- `SUPPORTED_Q`, `ON_TOPIC_Q`, `judge_inputs` and what counts as yes or no do not change.
- No migration. Never run `make eval`.

## Review Focus

1. A reply cut off by the token limit or filtered, with empty text, is held and not failed (Task 1).
2. "Supported" said yes and "on topic" is unreadable: held, with the yes kept and both calls paid for (Task 1).
3. A gateway error sent as HTTP 200 is still an outage, not an unreadable reply (Task 1, existing tests).
4. A reviewer can approve such an answer, and its citations are released (Task 1).
5. A finish reason the provider made up does not reach the log (Task 1).

---

### Task 1: Hold instead of fail

**Files:**
- Modify: `copilot/judges/base.py`, `copilot/judges/llm.py`, `copilot/grading.py`
- Test: `tests/test_judges.py`, `tests/test_grading.py`, `tests/test_graph.py`, `tests/test_gateway_replies.py`, `tests/test_graph_review.py`, `tests/test_eval_runner.py`

**Interfaces:**
- Produces: `class UnreadableReply(JudgeError)` in `copilot/judges/base.py`, same constructor. `LLMJudge.decide` raises it for a reply that is not yes or no. `grade` never lets it out.

- [ ] **Step 1: Write the judge tests:** an unreadable reply raises `UnreadableReply`; its message names the length and the finish reason (`stop`, `length` or `content_filter`; `other` for anything else) and not the text; a failed call does not raise it.
- [ ] **Step 2: Write the grading tests:** unreadable first call gives `checks_ok` true, both verdicts `None`, confidence 0, held, one usage row, and no second call; unreadable second call keeps the first verdict and both usage rows; the reason is logged; a plain `JudgeError` on either call still propagates with all usage.
- [ ] **Step 3: Change the two tests that expect a failure** for "neither yes nor no" (`test_graph.py`, `test_gateway_replies.py`): the run is `pending_review`, stores its draft, and its usage has the answer's and the judge's rows. Add the empty reply with finish reason `length`, and approving such a run.
- [ ] **Step 4: Write the eval tests:** an unreadable live verdict gives a held, marked attempt in a complete run; an unreadable marker reply, twice, leaves the attempt unmarked and the run incomplete (add it to the existing parametrized test).
- [ ] **Step 5: Run** the six files. Expected: the new and changed tests fail, except the marker's, which guards today's behaviour.
- [ ] **Step 6: Implement.** "On topic" is not asked after an unreadable "supported": the answer is held either way.
- [ ] **Step 7: Run** them again. Expected: all pass.
- [ ] **Step 8: Commit** `feat: hold answers the judge gives no verdict on`.

### Task 2: The review page and the records

**Files:**
- Create: `docs/decisions/0027-hold-when-the-judge-gives-no-verdict.md`
- Modify: `web/src/pages/ReviewListPage.tsx`, `web/src/pages/ReviewDetailPage.tsx`, `docs/decisions/README.md`, `PLAN.md` (Judge section), `README.md`

- [ ] **Step 1: Say "no verdict"** where both pages say "not asked".
- [ ] **Step 2: Write 0027.** Context: 7 failed attempts in three runs, and nobody knows what the replies said. Decision: the constraints above. Consequences: in the evals these move from failed to held and the score does not rise; they are now marked, so a run is slightly more likely to end incomplete; a comparison with an older run warns that the code that marks answers differs, though the verdicts are read the same way; a judge that always replies badly fills the queue instead of failing runs, and only the log shows why. Leave 0026 to #60: the index rows may conflict.
- [ ] **Step 3: Run** `make lint test test-integration test-slow check-web`. Expected: all pass.
- [ ] **Step 4: Commit** `docs: record holding when the judge gives no verdict`.
- [ ] **Step 5: Review.** One fresh reviewer for the whole branch. Fix what matters, remove containers and scratch files, push, and mark the pull request ready when CI is green.
