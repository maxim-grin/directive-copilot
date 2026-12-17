# Answer Wording Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Answers start with the answer and never claim that the directives lack something.

**Architecture:** Only the text of `SYSTEM_PROMPT` changes. The model's output format, the grading and the evals stay.

**Tech Stack:** Python 3.12, pytest.

**Spec:** `docs/superpowers/specs/2026-12-17-answer-wording-design.md`

## Global Constraints

- The new wording is the spec's, word for word. Everything before "If the chunks answer the question partly" stays.
- No change to `evals/`, `copilot/evals/`, `copilot/grading.py` or `copilot/judges/`: the run must compare with the baseline.
- Agents never run `make eval`. The pull request stays a draft until the owner has measured it.
- Record number 0029. 0028 is the limits record, on another branch.

## Review Focus

The eval and the owner's reading cover these; no unit test can:

1. The old and new rules contradict each other somewhere in the prompt.
2. "Never write that the directives do not state" stops the model from passing on a "not required" that a chunk does state.
3. A question with two parts, one answered: the missing part is still named.
4. "Couldn't find" makes the model set `answerable` to false for an answer it has.

---

### Task 1: The prompt and its record

**Files:**
- Modify: `copilot/graph.py` (`SYSTEM_PROMPT`)
- Create: `docs/decisions/0029-answers-say-what-was-not-found.md`
- Modify: `docs/decisions/README.md` (one row)
- Test: `tests/test_graph.py`

- [x] **Step 1: Extend the test.** `test_the_system_prompt_states_the_answering_rules` also requires `Start with the direct answer`, `'Yes, if ...' or 'No, unless ...'`, `never drop a condition`, `only if the question asks for it`, `"I couldn't find ... in the directives"` and `does not mean the answer is no`. It requires that `what is missing` and `do not state it` are gone.
- [x] **Step 2: Run** `uv run pytest tests/test_graph.py -k system_prompt`. Expected: fails on `Start with the direct answer`.
- [x] **Step 3: Change the prompt.**
- [x] **Step 4: Run** it again. Expected: pass.
- [x] **Step 5: Write the record:** why the model cannot say what the directives lack, the rule, and what it costs (someone may not learn of a gap they did not ask about; the marker may reject the new words).
- [x] **Step 6: Run** `make lint test`. Expected: pass. Commit `fix: answers say what could not be found`.
- [x] **Step 7: Review.** One fresh reviewer for the branch. Fix, run everything again, push once. Keep the draft.
