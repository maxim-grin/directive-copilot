# Review Queue Page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A reviewer opens a paged queue, reads a held draft with the source behind each citation, and approves, edits (dropping citations if needed) or rejects it.

**Architecture:** The store gains a keyset page and a count. `Pipeline.review` gains a drop-only `keep` list and its own refusal. The reviews routes split into a light paged list and a detail with chunk text. Two web pages (`/review`, `/review/:id`) use the regenerated types.

**Tech Stack:** FastAPI, LangGraph, SQLAlchemy text SQL, pydantic, React + TypeScript (no web test runner: type-check, lint and build are the web gate).

**Spec:** `docs/superpowers/specs/2026-12-08-review-queue-page-design.md`

## Global Constraints

- Order is `(created_at, id)` ascending, the order `SqlRunStore.pending` uses; the cursor is a keyset on that pair, never an offset or id alone.
- `GET /api/reviews`: `limit` default 20, maximum 50, minimum 1; response `{items, total, next_cursor}`; `total` is the pending count at the time of the request; `next_cursor` is `null` at the end (fetch `limit + 1` to know). A malformed cursor is 422. A list item has no `chunk_text`.
- `GET /api/reviews/{run_id}`: reviewer only (admins refused); 404 unknown run, 409 not `pending_review`; returns what `ReviewItemOut` carries today plus each citation's `index` (its position in the held draft).
- `DecisionIn.keep: list[int] | None`: allowed only with `edit` (the body validator refuses it otherwise, like `edited_answer`). Absent: every valid citation is kept. Present: non-empty, no duplicates, only indices of valid citations of the held draft. Refused with 422 and a fixed message before anything resumes; the run stays `pending_review`, no review row, no usage.
- The `keep` check lives in `Pipeline.review` as its own exception, mapped to 422 in the route; `NoValidCitation` still wins when the draft has no valid citation at all.
- The released edited answer carries exactly the kept citations; `_respond_review` still filters through `citation_is_valid`.
- Exact UI line under the edit box: "The edited text is not re-checked. Keep only citations that support it." Exact 409 text on the page: "Already resolved or expired".
- No reviewer note, reply text or exception string in any customer response or log; 409 and 422 messages stay fixed. No `chunk_text` in any customer or admin response.
- Chunk text is shown as text, split around the first occurrence of the quote with the quote in a `mark`; never as markup.
- Graph code never imports FastAPI; type hints and docstrings on every function; full-sentence test names; no task or plan references in code.
- `web/openapi.json` and `web/src/api/schema.d.ts` are regenerated with `make api-types`, never hand-edited.
- Commit subjects at most 50 characters; use `feat`, `test`, `docs`, `fix` or `chore` (not `ci`); push after every commit.

## Review Focus

- Items resolved between two page loads never skip or repeat a run; two runs with the same `created_at` are ordered by id.
- `keep` that is empty, has a duplicate, is out of range or negative, or names an invalid citation is 422 and leaves the run `pending_review`.
- A draft held before stage 3a (no `valid`, no source keys) shows in the detail without an error and can only be rejected.
- A decision or detail load that returns 409 (another reviewer won, or the run expired) shows "Already resolved or expired" with a way back; the form is never stuck.
- A chunk text containing markup, or a quote that is not found in its chunk text, renders as plain text without a highlight and without crashing.

---

## File Structure

- `copilot/runs.py` (`RunStore`, `SqlRunStore`), `tests/fake_runs.py`: paged pending and count.
- `copilot/graph.py` (`Pipeline.review`, `_respond_review`, `InvalidKeep`).
- `copilot/routes/reviews.py`: schemas, list, detail, decision; `web/openapi.json`, `web/src/api/schema.d.ts` regenerated.
- `web/src/api/client.ts`, `web/src/pages/ReviewListPage.tsx`, `web/src/pages/ReviewDetailPage.tsx`, `web/src/App.tsx`.
- `docs/decisions/0017-*.md` and its README row, `PLAN.md`.
- Tests: `tests/test_graph_review.py`, `tests/test_routes_reviews.py`, `tests/test_runs_integration.py` (or `tests/test_reviews_integration.py`), `tests/test_routes_runs.py` for the no-chunk-text guard if it needs a change.

### Task 1: Paged pending in the store

**Files:**
- Modify: `copilot/runs.py`, `tests/fake_runs.py`
- Test: `tests/test_runs_integration.py` (Postgres; runs in the CI `test-integration` job), and the fake's own use in Task 3

**Interfaces:**
- Produces on `RunStore`, `SqlRunStore` and `FakeRunStore`:
  - `pending_page(after: tuple[datetime, int] | None, limit: int) -> list[Run]`: `pending_review` runs ordered by `(created_at, id)` strictly after the key (all when `None`), at most `limit`.
  - `pending_count() -> int`: the number of `pending_review` runs.
- `pending()` stays only if something else still calls it; otherwise remove it from all three (grep first).

- [ ] **Step 1: Write failing tests** (integration, real SQL): `test_pending_page_returns_the_oldest_runs_first_up_to_the_limit`, `test_pending_page_after_a_key_returns_only_later_runs`, `test_pending_page_breaks_a_created_at_tie_by_id`, `test_a_run_resolved_between_pages_is_neither_skipped_nor_repeated`, `test_pending_count_counts_only_pending_review_runs`.
- [ ] **Step 2: Run** the integration file with `DATABASE_URL` set as the Makefile target does (`make test-integration` if it exists; read the Makefile). Expected: FAIL.
- [ ] **Step 3: Implement** with `_select` and the row-value comparison `(r.created_at, r.id) > (:after_created_at, :after_id)`; `pending_count` is one `SELECT count(*)`. Mirror both in `FakeRunStore` over its in-memory runs with the same ordering and tie-break.
- [ ] **Step 4: Run** the new tests and `make lint test`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: page the pending review runs`, then push.

### Task 2: Edit with `keep` in the graph

**Files:**
- Modify: `copilot/graph.py`
- Test: `tests/test_graph_review.py`

**Interfaces:**
- Consumes: the held draft's stored `citations` list (`valid` per entry, immutable after `_hold`).
- Produces: `Pipeline.review(run_id, reviewer_id, decision, edited_answer, note, keep: list[int] | None = None) -> Status`; `InvalidKeep(Exception)` raised before resuming when `decision == "edit"` and `keep` is empty, has a duplicate, has an out-of-range or negative index, or names a citation whose `valid` is not true (checked after `NoValidCitation`); the resume payload carries `keep`; `_respond_review` releases exactly the kept citations (still through `citation_is_valid`) when `keep` is present, all valid ones when absent. `keep` is ignored for approve and reject (the route refuses it earlier).

- [ ] **Step 1: Write failing tests**: `test_an_edit_with_keep_releases_only_the_kept_citations`, `test_an_edit_without_keep_releases_every_valid_citation`, `test_an_edit_with_an_empty_keep_is_refused_before_resuming`, `test_an_edit_with_a_duplicate_keep_index_is_refused`, `test_an_edit_with_an_out_of_range_or_negative_keep_index_is_refused`, `test_an_edit_keeping_an_invalid_citation_is_refused`, `test_a_refused_keep_leaves_the_run_pending_review`. Use the fakes already in the file.
- [ ] **Step 2: Run** `uv run pytest tests/test_graph_review.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the guard in `Pipeline.review` beside `NoValidCitation`, and the selection in `_respond_review`; docstrings name what each raises.
- [ ] **Step 4: Run** the tests and `make lint test`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: let an edit keep only some citations`, then push.

### Task 3: List, detail and `keep` over the API

**Files:**
- Modify: `copilot/routes/reviews.py`, `web/openapi.json`, `web/src/api/schema.d.ts`
- Test: `tests/test_routes_reviews.py` (move the 3a list tests that read `chunk_text` to the detail)

**Interfaces:**
- Consumes: Task 1 `pending_page`, `pending_count`; Task 2 `InvalidKeep`, `Pipeline.review(..., keep)`.
- Produces:
  - `ReviewSummaryOut`: `run_id`, `question`, `created_at`, `grade: ReviewGradeOut`, `citation_count: int`, `excerpt: str` (the draft's first 200 characters).
  - `ReviewPageOut`: `items: list[ReviewSummaryOut]`, `total: int`, `next_cursor: str | None`.
  - `ReviewCitationOut` gains `index: int`; `ReviewItemOut` stays the detail shape.
  - `GET /api/reviews?limit=&cursor=` and `GET /api/reviews/{run_id}`; `DecisionIn.keep: list[int] | None`, forbidden unless `decision == "edit"`; `InvalidKeep` maps to 422 with a fixed message of your choosing (for example "Keep at least one valid citation from the draft"), documented in the 422 `anyOf` like the existing one.
  - Cursor: an opaque string you encode from the last item's `(created_at, id)`; a malformed one is 422.

- [ ] **Step 1: Write failing tests**: list: `test_the_queue_pages_oldest_first_with_a_total_and_a_next_cursor`, `test_the_last_page_has_no_next_cursor`, `test_a_malformed_cursor_is_refused_with_422`, `test_a_limit_above_the_maximum_is_refused_with_422`, `test_a_list_item_has_no_chunk_text`, `test_an_empty_queue_returns_no_items_and_a_zero_total`, `test_an_admin_cannot_list_the_queue`. Detail: `test_the_detail_shows_each_citations_index_source_and_chunk_text`, `test_the_detail_of_an_unknown_run_is_404`, `test_the_detail_of_a_resolved_run_is_409`, `test_an_admin_cannot_open_a_detail`, `test_a_held_draft_without_source_keys_still_opens`. Keep: `test_keep_with_an_approve_or_reject_is_refused_with_422`, `test_an_edit_with_keep_releases_exactly_those_citations`, `test_an_edit_with_an_invalid_keep_is_refused_with_422_and_stays_pending`, `test_a_refused_keep_writes_no_review_row`. Guard: no customer or admin run response contains `chunk_text` (extend the 3a test if the new fields change it).
- [ ] **Step 2: Run** the file with `-q`. Expected: FAIL.
- [ ] **Step 3: Implement** the schemas and routes. Fetch `limit + 1` for `next_cursor`. `make api-types`, commit the generated files.
- [ ] **Step 4: Run** the tests, `make lint test` and `make check-web`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: page the review queue and add a detail`, then push.

### Task 4: The queue page

**Files:**
- Modify: `web/src/api/client.ts`, `web/src/App.tsx`
- Create: `web/src/pages/ReviewListPage.tsx`

**Interfaces:**
- Consumes: Task 3's regenerated types: client functions `listReviews(cursor?: string)`, `getReview(id: number)`, and `decide(id: number, body)` returning the result type; type aliases `ReviewPage`, `ReviewSummary`, `ReviewItem` in `client.ts` next to the existing ones.
- Produces: route `/review` (reviewer only) and the reviewer's `Home` renders the queue; a header link "Review" for reviewers; `/review/:id` routes to Task 5's page (stub it with a component Task 5 replaces, or add the route in Task 5).

- [ ] **Step 1: Implement.** The list shows, per item, the question, age, the confidence and the held-reason flags (`supported`, `on_topic`, `checks_ok`), citation count, the excerpt, and a link to `/review/:id`. Above the list: "N waiting" from the latest response's `total`. "Load more" appends the next page while `next_cursor` is set; an empty queue says "Nothing to review yet". A failed load shows "Request failed" with a retry; stale responses are dropped as `RunPage` does. Everything is rendered as text.
- [ ] **Step 2: Verify** with `make check-web`; say there is no web test runner.
- [ ] **Step 3: Commit** `feat: add the reviewer queue page`, then push.

### Task 5: The review page

**Files:**
- Create: `web/src/pages/ReviewDetailPage.tsx`
- Modify: `web/src/App.tsx` (route `/review/:id`, reviewer only)

**Interfaces:**
- Consumes: Task 4's client functions and types.
- Produces: the detail page.

- [ ] **Step 1: Implement.** Show the question, the draft answer, the grade and the held-reason flags, and each citation: quote, directive, section, edition, the PDF link and lookup hint exactly as `AnswerCard` renders them (reuse the markup, do not change `AnswerCard`), a "quote checked" or "quote not found in the chunk" mark from `valid`, and the chunk text with the quote in a `mark` (a small pure function that splits the text around the first occurrence of the quote, or returns the text unsplit when it is absent or the chunk text is `null`). A citation with a `null` directive says "Source not among the retrieved text". Controls: Approve; Reject; Edit, a textarea pre-filled with the draft plus a checkbox per valid citation (all ticked, invalid ones shown unticked and disabled), the exact line under the edit box from Global Constraints, and an optional note field. Approve and reject disable while a request is in flight. On success go to `/review` and reload the list. On 409 (decision or load) show "Already resolved or expired" and a link back; on 422 show the server's `detail`; on other failures "Request failed", keeping the form text. When no citation is valid, show why and offer reject only.
- [ ] **Step 2: Verify** with `make check-web`. If a local app with a fake LLM and judge can be started (look at the Makefile and README for a dev target), open a held run and report what the page shows and what was not checked; otherwise say plainly that the page was not seen in a browser.
- [ ] **Step 3: Commit** `feat: add the reviewer decision page`, then push.

### Task 6: ADR and plan docs

**Files:**
- Create: `docs/decisions/0017-reviewers-edit-by-dropping-citations-only.md`
- Modify: `docs/decisions/README.md` (index row), `PLAN.md`

**Interfaces:** none.

- [ ] **Step 1: Write ADR 0017** from `docs/decisions/template.md`: status Accepted, today's date. Context: an edit replaced only the answer text and nothing re-grades it. Decision: a reviewer can drop citations from an edit but not add them, so every released quote stays an exact substring of a retrieved chunk; the queue is a keyset-paged list with chunk text only in the detail, and its response is an object, not a bare list. Consequences: the edited prose is still not re-checked; adding citations is a possible follow-up needing every retrieved chunk stored.
- [ ] **Step 2: PLAN.md.** SPA routes gain `/review/:id`; the API table rows for `GET /api/reviews` (paged, `limit`, `cursor`, `total`, `next_cursor`), `GET /api/reviews/{run_id}` and the optional `keep` on the edit body; the review-queue step reflects what shipped and the admin audit view as the next PR. Add the README index row.
- [ ] **Step 3: Run** `make lint test`. Expected: PASS.
- [ ] **Step 4: Commit** `docs: record the drop-only edit decision`, then push; mark PR 33 ready only after the whole-branch review.
