# Hold and Resume Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A held run pauses at `interrupt()`; a reviewer lists the queue and resolves it, which resumes the graph and stores the outcome.

**Architecture:** `PostgresSaver` checkpoints the graph per `runs.thread_id`. A held run takes `hold -> review -> respond_review`; `review` holds only the `interrupt()`. `RunStore.resolve` writes the review and the run outcome in one guarded transaction.

**Tech Stack:** LangGraph, `langgraph-checkpoint-postgres`, psycopg 3, Alembic, FastAPI, pytest.

**Spec:** `docs/superpowers/specs/2026-12-07-hold-and-resume-design.md`

## Global Constraints

- Graph code never imports FastAPI (ruff `TID251`); type hints and docstrings on every function; full-sentence test names.
- Resume adds no usage rows; costs are stored when written.
- No secret or reply text in logs or errors.
- Statuses: `approved`, `edited`, `rejected`, `pending_review` already exist in `runs.status`; no change to that check.
- Both review routes need role `reviewer`; a customer or admin gets 403, a logged-out caller 401.
- `edit` needs a non-blank `edited_answer` of at most 4000 characters (my call); `approve` and `reject` forbid it. 422 otherwise.
- A released answer keeps only citations that pass the deterministic check (retrieved chunk, exact quote).
- Migrations 0005 and 0006 are new files; no existing migration changes.
- Expiry, `seen_at`, the review page and customer text for held or rejected runs are out of scope.

## Review Focus

- A resume with no checkpoint for the thread (a restored older database) must not restart the graph, call the model or change the run; the route answers 409.
- Two reviewers resolving one run at once: one review row, one 200, one 409.
- Approving a held draft that holds a forged citation releases the answer without that citation.
- A new `Pipeline` built after a restart resumes a run held by the old one.
- An edited answer that is blank, whitespace or over 4000 characters is 422 and the run stays `pending_review`.

---

## File Structure

- `pyproject.toml`, `uv.lock`: add `langgraph-checkpoint-postgres`.
- `copilot/checkpoint.py` (new): URL conversion and `setup_checkpointer`.
- `copilot/migrations/versions/0005_reviews.py`, `0006_checkpoint_tables.py` (new).
- `copilot/migrate.py`: call `setup_checkpointer` after Alembic.
- `docs/decisions/0013-human-review-uses-a-langgraph-checkpointer.md` (new), README note.
- `copilot/runs.py`, `tests/fake_runs.py`: `resolve`, `pending`, `thread_id`.
- `copilot/graph.py`: nodes, saver, `Pipeline.review`.
- `copilot/routes/reviews.py` (new), `copilot/routes/deps.py`, `copilot/api.py`, `copilot/routes/runs.py`: wiring and release rules.
- `web/src/pages/RunPage.tsx`, regenerated `web/openapi.json` and `web/src/api/schema.d.ts`.

### Task 1: Checkpointer dependency, tables and ADR

**Files:**
- Modify: `pyproject.toml`, `uv.lock`, `copilot/migrate.py`, `README.md`
- Create: `copilot/checkpoint.py`, `copilot/migrations/versions/0005_reviews.py`, `copilot/migrations/versions/0006_checkpoint_tables.py`, `docs/decisions/0013-human-review-uses-a-langgraph-checkpointer.md`
- Test: `tests/test_checkpoint.py`, `tests/test_migrate_integration.py`

**Interfaces:**
- Produces:
  - `checkpoint_url(database_url: str) -> str`: the SQLAlchemy URL with `+psycopg` removed, what psycopg accepts.
  - `setup_checkpointer(database_url: str) -> None`: runs `PostgresSaver.setup()` on its own autocommit connection; idempotent.
  - Table `reviews(id bigint identity pk, run_id bigint not null unique references runs, decision text not null check in ('approve','edit','reject'), edited_answer text, note text, reviewer_id bigint not null references users, created_at timestamptz not null default now())`.

- [x] **Step 1: Write failing tests.** Unit, `tests/test_checkpoint.py`: `test_the_psycopg_driver_suffix_is_removed_from_the_url`. Integration, in `tests/test_migrate_integration.py` (marker `integration`): `test_a_bare_alembic_upgrade_creates_the_checkpoint_tables`, `test_copilot_migrate_creates_them_and_a_second_run_changes_nothing`, `test_the_reviews_table_allows_one_review_per_run`.
- [x] **Step 2: Run** `uv run pytest tests/test_checkpoint.py -q`. Expected: FAIL on import. Integration against a local throwaway Postgres only.
- [x] **Step 3: Add the dependency** with `uv add langgraph-checkpoint-postgres`; if it does not resolve against `langgraph` 1.2.25, stop and report (spec risk). Implement `copilot/checkpoint.py`. 0005 creates `reviews` with `op.execute`, like 0004. 0006's `upgrade()` calls `setup_checkpointer` with the URL from the Alembic config; its `downgrade()` does nothing, with a comment saying why. `migrate()` calls `setup_checkpointer(database_url)` after `command.upgrade`, not in the "ahead" branch.
- [x] **Step 4: Write ADR 0013** from `docs/decisions/template.md`: LangGraph checkpointer chosen over a store-only resume; the library owns the checkpoint tables' schema; 0006 and `copilot.migrate` both call `setup()`; downgrade keeps them. README: one line in the migrations section.
- [x] **Step 5: Run** the unit test and the integration tests. Expected: PASS. Then `make lint test`.
- [x] **Step 6: Commit** `feat: add the checkpointer and reviews tables`, then push.

### Task 2: Run store

**Files:**
- Modify: `copilot/runs.py`, `tests/fake_runs.py`
- Test: `tests/test_runs_integration.py`

**Interfaces:**
- Consumes: the `reviews` table.
- Produces, on `RunStore`, `SqlRunStore` and `FakeRunStore`:
  - `Decision = Literal["approve", "edit", "reject"]` in `copilot/runs.py`.
  - `resolve(self, run_id: int, reviewer_id: int, decision: Decision, edited_answer: str | None, note: str | None, status: Status, final_answer: dict[str, Any] | None) -> bool`: inserts the review and updates `status`, `final_answer`, `resolved_at = now()` in one transaction `WHERE status = 'pending_review'`; `False`, nothing written, when the run was not pending.
  - `pending(self) -> list[Run]`: `pending_review` runs, oldest first.
  - `thread_id(self, run_id: int) -> UUID | None`.

- [x] **Step 1: Write failing integration tests:** `test_resolve_stores_the_review_and_the_outcome_together`, `test_resolve_on_a_run_that_is_not_pending_returns_false_and_writes_nothing`, `test_two_resolves_of_one_run_leave_one_review_and_one_winner` (two threads), `test_pending_lists_only_pending_review_runs_oldest_first`, `test_thread_id_returns_the_stored_id_or_none`.
- [x] **Step 2: Run** `uv run pytest -m integration tests/test_runs_integration.py -q` against a local database. Expected: FAIL.
- [x] **Step 3: Implement** the three methods with SQL text like `finish`; the unique `reviews.run_id` is a second guard, caught as `False`. `FakeRunStore` mirrors the behaviour, including the guard.
- [x] **Step 4: Run** the integration tests and `make lint test`. Expected: PASS.
- [x] **Step 5: Commit** `feat: resolve held runs in the run store`, then push.

### Task 3: Graph pause and resume

**Files:**
- Modify: `copilot/graph.py`, `copilot/routes/deps.py` (the `Pipeline(...)` call only, with `InMemorySaver` until Task 4)
- Test: `tests/test_graph.py`, `tests/test_graph_review.py` (new)

**Interfaces:**
- Consumes: `RunStore.resolve`, `pending`, `thread_id`; `Grade`; `_with_sources`.
- Produces:
  - `Pipeline.__init__(..., judge: Judge, threshold: float, saver: BaseCheckpointSaver[Any])`: `saver` appended last; `ask` passes `thread_id` (the UUID given to `runs.start`) in `configurable`.
  - `Pipeline.review(self, run_id: int, reviewer_id: int, decision: Decision, edited_answer: str | None, note: str | None) -> Status`: resumes with `Command(resume={...})`, tracing off; raises `NotResumable` (new, in `graph.py`) when the run has no thread, no checkpoint, or is not `pending_review`; raises `AlreadyResolved` (new) when `resolve` returns `False`.
  - Node order `grade -> hold -> review -> respond_review -> END` for held runs; `grade -> respond` otherwise.

- [x] **Step 1: Write failing tests** with `InMemorySaver`, fake judge, fake model:
  - `test_a_held_ask_pauses_with_pending_review_and_usage_stored_once`
  - `test_approve_resumes_and_stores_an_approved_run_with_the_sourced_answer`
  - `test_edit_resumes_and_stores_the_reviewers_text_with_the_drafts_valid_citations`
  - `test_reject_stores_a_rejected_run_with_no_final_answer`
  - `test_resuming_adds_no_usage_rows`
  - `test_approving_a_forged_citation_releases_the_answer_without_it`
  - `test_a_second_review_of_a_resolved_run_raises_not_resumable`
  - `test_a_run_whose_resolve_loses_the_race_raises_already_resolved` (fake store returning `False`)
  - `test_a_resume_with_no_checkpoint_does_not_call_the_model_or_change_the_run`
  - `test_a_new_pipeline_on_the_same_saver_resumes_a_held_run`
  - `test_a_confident_ask_still_ends_answered_without_pausing`.
- [x] **Step 2: Run** `uv run pytest tests/test_graph.py tests/test_graph_review.py -q`. Expected: FAIL.
- [x] **Step 3: Implement** per the spec's Design. `hold` calls `RunStore.finish(..., "pending_review", ...)` exactly as `_respond` does for held runs today, and `_respond` keeps only the not-held and failed branches. `review` returns only the `interrupt(...)` value into a new state key. `respond_review` maps decision to status (`approved`, `edited`, `rejected`), builds `final_answer` with `_with_sources` filtered to citations passing `grading`'s check (reuse its check; extract a small public helper there if none exists), and calls `resolve`. Update the existing `pipeline()` test helper and every `Pipeline(` caller (grep first) to pass `InMemorySaver()`.
- [x] **Step 4: Run** the covering tests, then `make lint test`. Expected: PASS.
- [x] **Step 5: Commit** `feat: pause held runs and resume on review`, then push.

### Task 4: Review API, release rules and run page

**Files:**
- Create: `copilot/routes/reviews.py`
- Modify: `copilot/routes/deps.py`, `copilot/api.py`, `copilot/routes/runs.py`, `web/src/pages/RunPage.tsx`, `web/openapi.json`, `web/src/api/schema.d.ts`
- Test: `tests/test_routes_reviews.py` (new), `tests/test_routes_runs.py`

**Interfaces:**
- Consumes: `Pipeline.review`, `RunStore.pending`, `NotResumable`, `AlreadyResolved`.
- Produces:
  - `GET /api/reviews -> list[ReviewItemOut]`, `ReviewItemOut(run_id, question, created_at, answer, citations: list[ReviewCitationOut(chunk_id, quote, valid: bool)], grade: ReviewGradeOut(confidence, supported, on_topic, checks_ok))`, oldest first.
  - `POST /api/reviews/{run_id}` with `DecisionIn(decision, edited_answer: str | None, note: str | None)` returning `ReviewResultOut(run_id, status)`; 404 unknown run, 409 for `NotResumable` and `AlreadyResolved`, 422 per Global Constraints.
  - `_detail` and the run list release `final_answer` for `answered`, `approved`, `edited`.
  - A real `PostgresSaver` built in `_build_pipeline` from `checkpoint_url(DATABASE_URL)` on a connection pool kept on app state and closed in the lifespan; the pool opens lazily, so a database that is down does not stop startup.

- [ ] **Step 1: Write failing tests:** the five Review Focus cases at route level; `test_a_customer_an_admin_and_a_logged_out_caller_are_refused_on_both_review_routes` (403, 403, 401); `test_the_queue_lists_oldest_first_with_each_citations_validity`; `test_the_owner_sees_an_approved_and_an_edited_answer_but_not_a_rejected_one`; `test_an_unknown_run_is_404`. Extend the existing every-route auth matrix test if it enumerates routes.
- [ ] **Step 2: Run** `uv run pytest tests/test_routes_reviews.py tests/test_routes_runs.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the router (`require_role("reviewer")`), the release rule in `copilot/routes/runs.py`, the saver wiring, and in `RunPage.tsx` show the answer for the same three statuses. Run `make api-types` and commit the generated files. No new customer wording.
- [ ] **Step 4: Run** the covering tests, `make lint test`, and the web checks (`typecheck`, `lint`, `build` from `web/package.json`). Expected: PASS.
- [ ] **Step 5: Commit** `feat: add the review queue API`, then push; mark PR 24 ready only after the whole-branch review.
