# Plain Answers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A released answer opens with a short plain paragraph and then gives the details, shown and measured as such.

**Architecture:** Option A of the spec: `Draft.answer` stays one string whose first paragraph is the short answer. A pure helper reads the shape in Python (eval report) and in TypeScript (UI). The prompt changes last, because its examples come from the owner.

**Tech Stack:** Python 3.12, pytest, React + TypeScript, `node --test`.

**Spec:** `docs/superpowers/specs/2026-12-18-plain-answers-design.md`

## Global Constraints

- Short answer: at most 40 words, one or two sentences; reported, never failing a run.
- Jargon not allowed in the short answer: mol/kmol, AAAQO, licensee, Lahee, 10³ m³ written without words. Kept in eval code, not in `evals/cases.yaml`.
- No migration, no change to `Draft`, the judge, search or `evals/cases.yaml`.
- The jargon list lives outside `matching.py`, `scoring.py` and `judges/llm.py`: those are hashed into `marking_sha256`, and a change there makes every comparison with 0032's runs warn.
- Example answers are written by the owner and are not eval questions; no eval question appears in `SYSTEM_PROMPT`.
- Never run `make eval`; the owner does. `make eval-compare` is free.
- Gate after the work: search unchanged from the new baselines (48 of 66 in the run behind 0033), answers inside the limits of the record the owner writes from two fresh baselines on ten passages (not 0032's), fixed refusals 9 of 9, off-topic 9 of 9.

## Decisions settled in review

- No check at run time: the eval report only (spec sections 1 and 4 now agree).
- The "local bylaws are not covered" rule asks the model to state something no chunk says. The plan words it as a ban (never claim anything about local rules) and adds no statement of its own.
- The short-answer statistics are reported separately for answers (outcome `answered`) and refusals (outcome `refused`). Held, failed and error attempts are left out.

## Review Focus

- An answer with no blank line (every stored run, and a reviewer edit that removes it) shows whole and unemphasised, never blank or cut.
- A blank line made of spaces, or `\r\n\r\n`, still ends the first paragraph.
- Exactly 40 words passes; 41 counts as over.
- A first paragraph holding `<b>` or Markdown renders as text.
- Jargon matching ignores case and does not fire inside another word ("licensees" counts, "unlicensed" does not matter either way but must not crash).

---

### Task 1: Read the shape of an answer in Python

**Files:**
- Create: `copilot/evals/shape.py`
- Test: `tests/test_eval_shape.py`

**Interfaces:**
- Produces: `MAX_SHORT_WORDS = 40`; `JARGON: tuple[str, ...]`; `first_paragraph(answer: str) -> tuple[str, bool]` (the paragraph, and whether details follow); `short_words(answer: str) -> int`; `jargon_in(answer: str) -> list[str]` (terms found in the first paragraph, lower-case).

- [x] **Step 1: Write the failing tests** named `test_a_blank_line_made_of_spaces_ends_the_first_paragraph`, `test_an_answer_without_a_blank_line_has_no_details`, `test_forty_words_are_not_over_and_forty_one_are`, `test_jargon_is_found_in_the_first_paragraph_only`, `test_jargon_matches_whatever_the_case`.
- [x] **Step 2: Run them; expect import failure.** `uv run pytest tests/test_eval_shape.py -q`
- [x] **Step 3: Implement** the four names above in `copilot/evals/shape.py`. Split on `re.split(r"\n[ \t]*\n", answer.strip(), maxsplit=1)` after normalising `\r\n`; words by `str.split()`; `10³ m³` by the pattern `10[³3]\s*m[³3]`.
- [x] **Step 4: Run them; expect pass,** then `make lint`.
- [x] **Step 5: Commit** `feat: read the shape of an answer`

### Task 2: Report lines, and today's numbers for free

**Files:**
- Modify: `copilot/evals/report.py` (`_summary`, around line 271)
- Test: `tests/test_eval_report.py`

**Interfaces:**
- Consumes: Task 1's `short_words`, `jargon_in`, `first_paragraph`, `MAX_SHORT_WORDS`.
- Produces: five labelled lines in `_summary`, so they appear per level and for all, each in `_rate` form (`hits/count`): `answers: short answer over 40 words`, `answers: jargon in short answer`, `answers: has details`, `refusals: short answer over 40 words`, `refusals: jargon in short answer`. Answers are attempts with outcome `answered`, refusals those with `refused`, and both need an `answer` that is not `None`. No change to `VERSION` or the saved file.

- [x] **Step 1: Write the failing test** `test_the_summary_reports_answers_and_refusals_apart_per_level`, using the helpers already in that test file to build attempts with chosen answers.
- [x] **Step 2: Run it; expect FAIL** (missing keys).
- [x] **Step 3: Implement** the lines in `_summary`. It must not call a model or the database.
- [x] **Step 4: Run** `uv run pytest tests/test_eval_report.py -q`; expect pass.
- [ ] **Step 5: Measure** with `make eval-compare` on the owner's two new baseline files once they are pushed (free, calls nothing), and copy the new lines into the PR description as today's numbers. A hand count on 0032's two baselines gave: no answer has a second paragraph, the first paragraph is over 40 words in 21 of 24 (run 1) and 22 of 25 (run 2) curious answers, and 3 of 12 and 3 of 11 professional ones.
- [x] **Step 6: Commit** `feat: report short answer length and jargon`

### Task 3: Show the first paragraph first

**Files:**
- Create: `web/src/splitAnswer.ts`, `web/tests/splitAnswer.test.mjs`
- Modify: `web/src/AnswerCard.tsx` (the `<p>` at line 36), `web/src/pages/ReviewDetailPage.tsx` (line 176), `web/src/styles.css`

**Interfaces:**
- Produces: `splitAnswer(answer: string): { lead: string; rest: string | null }`. `rest` is `null` when there is no blank line; `lead + rest` loses nothing but the separating blank line.

- [x] **Step 1: Write the failing tests** in the style of `web/tests/splitAtQuote.test.mjs`: no blank line gives `rest: null` and the whole answer as `lead`; a spaces-only line and `\r\n\r\n` both split; text with `<b>` is returned untouched.
- [x] **Step 2: Run** `make lint-web`; expect the new tests to fail.
- [x] **Step 3: Implement** `splitAnswer`, then render `lead` in a `<p className="lead">` and `rest` in a second `<p style={{ whiteSpace: "pre-wrap" }}>`, only when `rest` is not `null`; otherwise the single paragraph as today. `.lead` is emphasised by weight, in the existing flat style, no new colour.
- [x] **Step 4: Run** `make lint-web`; expect pass.
- [x] **Step 5: Commit** `feat: show the short answer first`

### Task 4: The prompt (blocked on the owner's examples)

**Files:**
- Modify: `copilot/graph.py` (`SYSTEM_PROMPT`, lines 29 to 54)
- Test: `tests/test_graph.py` (next to the rule checks around line 201)

**Interfaces:**
- Consumes: two or three example answers from the owner, as text only (no chunk numbers or quotes). Their topics are proposed in the PR; none may be an eval question.

- [ ] **Step 1: Write the failing tests** `test_the_prompt_asks_for_a_short_first_paragraph_then_details`, `test_the_prompt_makes_no_claim_about_local_rules`, `test_the_prompt_bans_yes_or_no_openings_for_other_questions`, `test_the_prompt_tells_off_topic_questions_what_the_app_covers` (the prompt names Directives 017 and 060 and says an off-topic question never gets "I couldn't find"), `test_no_eval_question_is_quoted_in_the_prompt` (four consecutive words shared with any question in `evals/cases.yaml` or `evals/neighbours.yaml` fail it, as in `tests/test_rewrite_probe.py` if #68 has merged).
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Edit the prompt:** the shape (first paragraph at most 40 words, blank line, details), the six writing rules of spec section 2 (the bylaw rule as decided above, and no "Yes." or "No." opening unless the question is yes or no), the two kinds of "no answer" of spec section 1 (the off-topic wording only once the owner approves it), the owner's examples. Remove "Be brief and warm" and "Start with the direct answer" where the new text replaces them; keep every rule about chunks, quotes, numbers and "I couldn't find".
- [ ] **Step 4: Run** `make test lint`; expect pass.
- [ ] **Step 5: Commit** `feat: ask for a short answer first`

### Task 5: Ready for the owner's eval

- [ ] **Step 1:** `make lint test lint-web` pass; push; `gh pr ready` only after the owner's run is read.
- [ ] **Step 2:** Blocked on the owner's limits record. Then tell the owner the command (`make eval AGAINST=<new baseline>`), the gate in Global Constraints, and what to read: the three neighbour questions and every professional case, for lost figures and sections. Then the 30 unseen questions, once.
- [ ] **Step 3:** At merge, add `docs/decisions/<next number>-plain-answers-first.md` with the measured result and limits for the next change.
