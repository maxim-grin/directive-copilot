# Quotes That Differ Only In Line Breaks Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A quote passes the check when it differs from the stored text only in whitespace.

**Architecture:** `citation_is_valid` compares the quote and the chunk with every run of whitespace turned into one space. Everything that checks quotes already calls it. The review page's highlighter gets the same rule, in its own file so that Node can test it.

**Tech Stack:** Python 3.12, pytest, TypeScript, Node 22's built-in test runner. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-17-quote-line-breaks-design.md`

## Global Constraints

- Only whitespace is ignored. Dots, words, case, punctuation and symbols still count.
- A space where the text has none still fails: "off- lease" is not "off-lease".
- The quote is stored and shown as the model wrote it. The prompt does not change.
- No ingest, no migration, no eval run. Never run `make eval`.
- Merged decision records are not edited. Record 0026 amends 0020 and 0002 from its own text and their rows in the index.

## Review Focus

1. A non-breaking space or tab in the quote or the text counts as whitespace (Task 1).
2. A quote that starts or ends with a line break passes, and its highlight holds no extra space (Tasks 1 and 2).
3. A quote with characters that mean something in a pattern, such as `(5%)` or `[...]`, neither crashes the review page nor marks other text (Task 2).
4. A reviewer who approves such an answer releases its citation, not an answer without sources (Task 1).
5. Quotes that overlap still print each character once (Task 2).

---

### Task 1: The check

**Files:**
- Modify: `copilot/grading.py` (`citation_is_valid`)
- Test: `tests/test_grading.py`, `tests/test_graph_review.py`

**Interfaces:**
- Produces: `citation_is_valid(citation: Citation, chunks: list[Passage]) -> bool`, unchanged in signature.

- [x] **Step 1: Write the tests** in `tests/test_grading.py`, on two chunks with the stored text of 060 8.10.4 1) and 7.3, line breaks included.
  - `test_a_quote_that_differs_only_in_whitespace_passes`: the two real quotes from `baseline-1` `flare-went-out` attempt 2; the first with a tab, with a non-breaking space, and with a line break at each end.
  - `test_a_quote_that_differs_in_more_than_whitespace_fails`: the first quote cut with `...`, with `…` and with `[...]`; "chief administrative officer" for "chief administrator"; "the duty holder" for "The duty holder"; "off- lease" and "offlease" for "off-lease".
- [x] **Step 2: Write** `test_approving_releases_a_quote_that_differs_in_whitespace` in `tests/test_graph_review.py`: the judge holds it, approve releases it with its one citation, quoted as the model wrote it.
- [x] **Step 3: Run** `uv run pytest tests/test_grading.py tests/test_graph_review.py`. Expected: the first and third tests fail. The second passes before the change too: it guards it.
- [x] **Step 4: Implement.** `str.split()` without an argument covers every kind of whitespace.
- [x] **Step 5: Run** the same command. Expected: all pass. Then check the guard: with whitespace removed instead of collapsed, "off- lease" must fail the test. Undo it.
- [x] **Step 6: Commit** `fix: ignore whitespace when checking quotes`.

### Task 2: The highlight

**Files:**
- Create: `web/src/splitAtQuote.ts` (moved from `web/src/pages/ReviewDetailPage.tsx`), `web/tests/splitAtQuote.test.mjs`
- Modify: `web/src/pages/ReviewDetailPage.tsx`, `web/package.json` (script `test`: `node --test tests/*.test.mjs`), `Makefile` (`lint-web` runs it), `README.md` (Web app section)

**Interfaces:**
- Produces: `splitAtQuote(text: string, quotes: string[]): { text: string; hit: boolean }[]`, unchanged in signature.

- [x] **Step 1: Move the function** without changing it. The test is plain JavaScript outside `src`, so the type check needs no Node types.
- [x] **Step 2: Write the tests:** a quote with spaces marks the text with its line breaks; a quote with a line break at each end marks no extra space; `(5%)` is marked, and `[...]` marks nothing; an empty or blank quote marks nothing; two overlapping quotes give segments that join back to the text.
- [x] **Step 3: Run** `cd web && npm ci && npm test`. Expected: only the first two fail.
- [x] **Step 4: Implement** with one pattern per quote: its words, escaped, joined by `\s+`.
- [x] **Step 5: Run** `make check-web`. Expected: pass, with the tests in its output.
- [x] **Step 6: Commit** `fix: highlight quotes across line breaks`.

### Task 3: Records, replay and review

**Files:**
- Create: `docs/decisions/0026-quotes-may-differ-in-whitespace.md`
- Modify: `docs/decisions/README.md`, `CLAUDE.md` (invariant), `PLAN.md` (grade step 1), `README.md` (citation check)

- [x] **Step 1: Write 0026.** Context: six answers in three runs, and why 0020's breaks between list items stay. Decision: the rule and what still fails. Consequences: a quote can run across two list items or table cells as if they were one line, as it could before by copying the break; a released quote may not be a literal substring; the evals' quote rate rises to 53 and 54 of 57 for the same answers, and a comparison does not warn about it; the answers now reach the judge, which can hold them.
- [x] **Step 2: Update** every place that says "exact substring": `CLAUDE.md`, `PLAN.md` step 1, `README.md`. The prompt in `copilot/graph.py` and the draft's shape in `PLAN.md` keep it: they say what the model must do.
- [x] **Step 3: Replay** every answer quote in both baseline files through `main`'s function and the branch's, with a throwaway script. Expected: 278 quotes, the old result equal to the saved one for all, and exactly five changes: `baseline-1` `flare-went-out` attempts 1, 2 (two quotes) and 3, and `baseline-2` attempt 1. **If any other quote changes, stop and tell the owner.** List the five in the pull request.
- [x] **Step 4: Run** `make lint test test-integration test-slow check-web`. Expected: all pass.
- [x] **Step 5: Commit** `docs: record the whitespace rule for quotes`.
- [x] **Step 6: Review.** One fresh reviewer for the whole branch. Fix what matters, remove containers and scratch files, push, and mark the pull request ready when CI is green.
