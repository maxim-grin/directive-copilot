# Stable Citations Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every citation shows directive, section and edition with a link to the AER PDF; a held draft stores its sources; no answer is released without a valid citation.

**Architecture:** One `source_url(directive)` function shared by ingest and the API. `_hold` stores each citation's source and chunk text with the draft. The review route refuses approve and edit when no stored citation is valid. The citation card renders the link and a lookup hint.

**Tech Stack:** FastAPI, LangGraph, pydantic, React + TypeScript (no web test runner: type-check, lint and build are the web gate).

**Spec:** `docs/superpowers/specs/2026-12-07-stable-citations-design.md`

## Global Constraints

- The link is `https://static.aer.ca/prd/documents/directives/Directive{n}.pdf` with `n` the stored directive string (`"060"`), from one function, `copilot.parse.source_url(directive: str) -> str`, used by ingest and the API.
- Stored held-draft citation keys: `directive`, `edition` (ISO date), `section`, `heading`, `chunk_text`; each `None` for a chunk that was not retrieved. Readers treat missing keys (drafts held before this change) as `None`.
- Customers and admins never receive `chunk_text`; only `GET /api/reviews` (reviewer) does.
- Approve and edit with no stored citation whose `valid` is true: 422, fixed message "A valid citation is required to release an answer", raised before anything resumes, so the run stays `pending_review`. Reject is unaffected. Refusals are not held and are unchanged.
- No reviewer note, reply text or exception string in any customer response or log.
- Graph code never imports FastAPI; type hints and docstrings on every function; full-sentence test names; no task or plan references in code.
- The generated `web/openapi.json` and `web/src/api/schema.d.ts` are regenerated with `make api-types`, never hand-edited.
- External links open in a new tab with `rel="noopener noreferrer"`; everything is rendered as text, never markup.

## Review Focus

- A held draft stored before this change (no source keys, maybe no `valid`) still lists in `GET /api/reviews` without an error and with `None` sources; a run that cannot be approved (no valid citation) is rejectable.
- An approve or edit refused with 422 leaves the run `pending_review`, writes no review row and no usage, and the checkpoint is untouched.
- A citation whose chunk was not retrieved has no link and says so; a directive string that is empty or unknown yields `source_url` `None`, never a malformed URL.
- No customer or admin response contains `chunk_text`.
- A re-ingest between holding and reviewing cannot change what the reviewer sees.

---

## File Structure

- `copilot/parse.py`: `source_url`. `copilot/graph.py`: `_hold` stores sources; `NoValidCitation`; `Pipeline.review` guard. `copilot/routes/reviews.py`, `copilot/routes/runs.py`: schema fields, link, 422.
- `web/src/AnswerCard.tsx`, `web/src/api/client.ts` (type alias only if needed), regenerated API files.
- Tests: `tests/test_parse.py` (or a new small file for the pure function), `tests/test_graph_review.py`, `tests/test_routes_reviews.py`, `tests/test_routes_runs.py`.

### Task 1: One source URL function

**Files:**
- Modify: `copilot/parse.py`
- Test: `tests/test_source_url.py` (new, pure, not marked slow)

**Interfaces:**
- Produces: `source_url(directive: str) -> str`: `SOURCE_URL.format(directive)` for a non-blank directive of digits and letters only; raises `ValueError` for blank or anything with characters outside `[0-9A-Za-z]` (a link is built from stored data, so a malformed value must not become a URL). `_parse` calls it for `Directive.source_url`.

- [x] **Step 1: Write failing tests:** `test_source_url_builds_the_aer_pdf_link_for_directive_060`, `..._for_directive_017`, `test_source_url_rejects_a_blank_directive`, `test_source_url_rejects_a_directive_with_a_slash_or_space`.
- [x] **Step 2: Run** `uv run pytest tests/test_source_url.py -q`. Expected: FAIL.
- [x] **Step 3: Implement** `source_url` next to `SOURCE_URL`; change `_parse` to call it.
- [x] **Step 4: Run** the tests and `make lint test` (and `make test-slow`, since `test_parse` asserts the ingest URL). Expected: PASS.
- [x] **Step 5: Commit** `feat: build the directive link in one place`, then push.

### Task 2: Held drafts store their sources

**Files:**
- Modify: `copilot/graph.py` (`_hold`)
- Test: `tests/test_graph_review.py`

**Interfaces:**
- Consumes: `Passage` (`chunk_id`, `directive`, `edition_date`, `section`, `heading`, `text`), the graph state `chunks`.
- Produces: the stored draft JSON's `citations[i]` gains `directive`, `edition`, `section`, `heading`, `chunk_text`, next to `chunk_id`, `quote`, `valid`; `None` for a chunk id not among the retrieved passages.

- [ ] **Step 1: Write failing tests:** `test_a_held_draft_stores_each_citations_source_and_chunk_text`, `test_a_held_draft_citing_an_unretrieved_chunk_stores_none_for_its_source`. Use the existing fakes in the file.
- [ ] **Step 2: Run** `uv run pytest tests/test_graph_review.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** in `_hold`, where `valid` is already added per citation; reuse the `chunk_id -> Passage` mapping idea from `_with_sources` if it can be shared without duplicating it.
- [ ] **Step 4: Run** the tests and `make lint test`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: store the source of each held citation`, then push.

### Task 3: API link, queue source and the citation rule

**Files:**
- Modify: `copilot/graph.py` (`NoValidCitation`, `Pipeline.review`), `copilot/routes/reviews.py`, `copilot/routes/runs.py`, `web/openapi.json`, `web/src/api/schema.d.ts`
- Test: `tests/test_routes_reviews.py`, `tests/test_routes_runs.py`, `tests/test_graph_review.py`

**Interfaces:**
- Consumes: Task 1 `source_url`, Task 2's stored keys.
- Produces: `CitationOut.source_url: str | None`; `ReviewCitationOut` gains `directive`, `edition`, `section`, `heading`, `chunk_text`, `source_url`, all `str | None`; `NoValidCitation(Exception)` raised by `Pipeline.review` for `approve` or `edit` when the stored draft has no citation with `valid` true, before resuming; the route maps it to 422 with the fixed message; `reject` never raises it.

- [ ] **Step 1: Write failing tests:** reviews: `test_the_queue_shows_each_citations_source_chunk_text_and_link`, `test_a_held_draft_without_source_keys_still_lists`, `test_approving_a_draft_with_no_valid_citation_is_refused_with_422`, `test_editing_a_draft_with_no_valid_citation_is_refused_with_422`, `test_rejecting_a_draft_with_no_valid_citation_succeeds`, `test_a_refused_approval_leaves_the_run_pending_review` (status, no review row, `resolved_at` empty). runs: `test_a_run_detail_citation_carries_the_directive_link`, `test_no_customer_or_admin_response_contains_chunk_text`, `test_a_citation_without_a_directive_has_no_link`. Graph: `test_the_review_guard_checks_validity_before_resuming`.
- [ ] **Step 2: Run** the three files with `-q`. Expected: FAIL.
- [ ] **Step 3: Implement.** `_item` reads the new keys with `.get`; the link is `source_url(directive)` when the directive is a non-blank string and otherwise `None` (catch `ValueError`, return `None`). The run detail adds `source_url` to each stored released citation the same way. Keep the 422 message fixed; the run detail's released citations keep their existing fields. Then `make api-types` and commit the generated files.
- [ ] **Step 4: Run** the tests, `make lint test` and `make check-web`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: link citations and require a valid one`, then push.

### Task 4: The citation card

**Files:**
- Modify: `web/src/AnswerCard.tsx`

**Interfaces:**
- Consumes: the regenerated `Citation` type with `source_url`.

- [ ] **Step 1: Implement.** Per citation: the quote, then "Directive 060, section 7.10, edition 2022-03-01" as today, then a link "Open Directive 060 (PDF)" (`target="_blank"`, `rel="noopener noreferrer"`) when `source_url` is set, then the hint "In the PDF, search for section 7.10" when a section is set. A citation with no directive keeps "Source not among the retrieved text" and shows no link or hint. Remove the line "citations not yet checked": released citations are checked by construction.
- [ ] **Step 2: Verify** with `make check-web`; there is no web test runner, so say so. If a local app with a fake LLM and judge can be started, open a run with a citation and report what the card shows and what was not checked.
- [ ] **Step 3: Commit** `feat: show the source link on every citation`, then push; mark PR 28 ready only after the whole-branch review.
