# Expiry and Notice Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Held runs expire after `REVIEW_TTL_HOURS`, and a customer sees review outcomes on their next page load.

**Architecture:** The existing cleaner loop gains a second guarded sweep. `runs.seen_at` plus two small endpoints drive a banner that fetches on load and on route change. Wording depends on the viewer's role.

**Tech Stack:** FastAPI, SQLAlchemy text SQL, Alembic, React + TypeScript (no web test runner: type-check, lint and build are the web gate).

**Spec:** `docs/superpowers/specs/2026-12-07-expiry-and-notice-design.md`

## Global Constraints

- No reviewer note, reply text or exception string in a customer response or log.
- Graph code never imports FastAPI; type hints and docstrings on every function; full-sentence test names.
- Expiry and `seen` write no usage rows and never touch the graph or checkpoints.
- The sweep and `resolve` share the guard `WHERE status = 'pending_review'`.
- Migration 0007 is a new file; no existing migration changes. `Status` and the generated API types gain `expired`.
- `REVIEW_TTL_HOURS` is a `PositiveInt`, default 72. Customers see "We couldn't verify an answer to this question." for `rejected` and `expired`; lists say "Couldn't verify"; admins see "Rejected" and "Expired".
- Notices cover only `approved`, `edited`, `rejected`, `expired`; a normal `answered` run never raises one. Reviewers keep the 403 on `/api/runs`.
- A change that adds an architectural decision adds an ADR (`0014`).

## Review Focus

- A reviewer and the sweep racing on one held run: one winner, one outcome, no review row for the loser.
- A review attempt on an expired run returns 409, not 500, though its checkpoint still waits at `review`.
- A customer cannot see or mark another customer's run (404 on `seen`); the unseen list holds only the caller's own questions.
- Expiry boundaries: a run just under and just over the TTL; `running`, `failed`, `answered` and already resolved runs untouched.
- The banner never blocks navigation when a fetch fails, never shows a normal answered run, and does not reappear after Dismiss or opening the run.

---

## File Structure

- `copilot/migrations/versions/0007_expired_and_seen.py` (new); `docs/decisions/0014-unreviewed-runs-expire.md` (new).
- `copilot/runs.py`, `tests/fake_runs.py`: status, `seen_at`, store methods.
- `copilot/settings.py`, `copilot/cleaner.py`, `copilot/api.py`, `README.md`: setting and sweep.
- `copilot/routes/runs.py`: unseen list, `seen`, `unseen` flag.
- `web/src/runStatus.ts`, `web/src/NoticeBanner.tsx` (new), `web/src/App.tsx`, `web/src/api/client.ts`, the three pages, regenerated `web/openapi.json` and `schema.d.ts`.

### Task 1: Schema and run store

**Files:**
- Create: `copilot/migrations/versions/0007_expired_and_seen.py`, `docs/decisions/0014-unreviewed-runs-expire.md`
- Modify: `copilot/runs.py`, `tests/fake_runs.py`
- Test: `tests/test_runs_integration.py`, `tests/test_migrate_integration.py`

**Interfaces:**
- Produces:
  - `Status` gains `"expired"`; `OUTCOME_STATUSES: tuple[Status, ...] = ("approved", "edited", "rejected", "expired")`; `Run.seen_at: datetime | None`.
  - On `RunStore`, `SqlRunStore`, `FakeRunStore`:
    - `expire_unreviewed(self, ttl: timedelta) -> int`: `UPDATE ... SET status = 'expired', resolved_at = now() WHERE status = 'pending_review' AND created_at < now() - :ttl`; returns the row count.
    - `unseen(self, user_id: int) -> list[Run]`: that user's runs in `OUTCOME_STATUSES` with `seen_at` null, newest first.
    - `mark_seen(self, run_id: int, user_id: int) -> bool`: sets `seen_at = now()` where null for that owner's run; `False` only for an unknown run or another user's; `True` on a repeat.
  - `pending()` orders in SQL by `created_at, id` (no list reversal).

- [x] **Step 1: Write failing tests.** Integration (marker `integration`): `test_the_migration_adds_expired_and_seen_at`; `test_expire_unreviewed_expires_only_held_runs_older_than_the_ttl` (a held run just under and just over the age, plus running, failed, answered, approved); `test_the_sweep_and_resolve_racing_on_one_run_leave_one_winner` (two threads, one review row at most); `test_pending_orders_oldest_first_and_breaks_ties_by_id`; `test_unseen_lists_only_the_users_outcomes_with_null_seen_at_newest_first`; `test_mark_seen_is_idempotent_and_false_for_another_users_run`. In `tests/test_migrate_integration.py`, update the head-revision asserts to `0007`.
- [x] **Step 2: Run** `uv run pytest -m integration tests/test_runs_integration.py tests/test_migrate_integration.py -q` against a local throwaway Postgres only. Expected: FAIL.
- [x] **Step 3: Implement.** 0007 drops and re-adds the `runs.status` CHECK with `expired` added (the inline CHECK in 0004 is unnamed: read its real name from `pg_constraint` and write it into the migration), and adds `runs.seen_at timestamptz`; downgrade removes `seen_at` and restores the old CHECK after moving `expired` rows to `failed`, with a comment. `_select` returns `seen_at`. `FakeRunStore` mirrors all three methods and the ordering. ADR 0014 from `docs/decisions/template.md`: expire held runs by TTL from the existing loop, store-only, never through the graph; rejected alternatives CronJob and push.
- [x] **Step 4: Run** the same tests and `make lint test`. Expected: PASS.
- [x] **Step 5: Commit** `feat: expire held runs and track seen outcomes`, then push.

### Task 2: Sweep and setting

**Files:**
- Modify: `copilot/settings.py`, `copilot/cleaner.py`, `copilot/api.py`, `README.md`
- Test: `tests/test_cleaner.py`, `tests/test_settings.py`

**Interfaces:**
- Consumes: `RunStore.expire_unreviewed`, `expire_stale`.
- Produces: `Settings.review_ttl_hours: PositiveInt = 72`; `expire_loop(runs: RunStore, database_url: str, review_ttl: timedelta, interval: float = 60.0) -> None`; `api.py`'s lifespan passes `timedelta(hours=settings.review_ttl_hours)`.

- [x] **Step 1: Write failing tests:** `test_the_loop_runs_both_sweeps_each_tick`; `test_a_failing_sweep_is_logged_without_the_password_and_the_other_still_runs`; `test_the_default_ttl_is_72_hours_and_zero_is_rejected`.
- [x] **Step 2: Run** `uv run pytest tests/test_cleaner.py tests/test_settings.py -q`. Expected: FAIL.
- [x] **Step 3: Implement.** Each sweep sits in its own `try`, so one failing does not skip the other; the log line stays `error_summary`. README: add `REVIEW_TTL_HOURS` next to the other settings.
- [x] **Step 4: Run** the tests and `make lint test`. Expected: PASS.
- [x] **Step 5: Commit** `feat: expire unreviewed runs on a timer`, then push.

### Task 3: Notice API

**Files:**
- Modify: `copilot/routes/runs.py`, `web/openapi.json`, `web/src/api/schema.d.ts`
- Test: `tests/test_routes_runs.py`

**Interfaces:**
- Consumes: `RunStore.unseen`, `mark_seen`.
- Produces: `GET /api/runs?unseen=true` (customer: own unseen outcomes newest first; admin: `[]`; reviewer: 403 as today); `POST /api/runs/{run_id}/seen` -> 204, owner only, 404 otherwise, idempotent; `RunSummary.unseen: bool` (`seen_at is None and status in OUTCOME_STATUSES`); `expired` in the schema and generated types.

- [x] **Step 1: Write failing tests:** the unseen list holds only the caller's four statuses; admin gets `[]`, reviewer 403; `seen` marks and repeats as 204; another user's run id is 404 and unchanged; an `answered` run never appears in the list; no customer response contains the reviewer's note (seed a review with a distinctive note); an expired run's detail releases no answer; `review()` on an expired run is 409 with its checkpoint still at `review`; `RunSummary.unseen` is true then false after `seen`.
- [x] **Step 2: Run** `uv run pytest tests/test_routes_runs.py -q`. Expected: FAIL.
- [x] **Step 3: Implement** the query parameter on `list_runs` and the new route with the existing `Reader` and `store_errors` pattern; the `seen` route is `def`. Run `make api-types` and commit the generated files.
- [x] **Step 4: Run** the tests, `make lint test`, and `make check-web`. Expected: PASS.
- [x] **Step 5: Commit** `feat: list and mark unseen review outcomes`, then push.

### Task 4: Banner, wording and run page

**Files:**
- Create: `web/src/NoticeBanner.tsx`
- Modify: `web/src/runStatus.ts`, `web/src/App.tsx`, `web/src/api/client.ts`, `web/src/pages/RunPage.tsx`, `web/src/pages/QuestionsPage.tsx`, `web/src/pages/AskPage.tsx`

**Interfaces:**
- Consumes: the Task 3 endpoints and generated types.
- Produces: `statusWords(status: Run["status"], role: Role): string` replacing `STATUS_WORDS` (customer: `rejected` and `expired` both "Couldn't verify"; admin: "Rejected", "Expired"; the other words as today); `NOT_VERIFIED = "We couldn't verify an answer to this question."`; client `listUnseen(): Promise<RunSummary[]>`, `markSeen(id: number): Promise<void>`; `NoticeBanner` rendered in `App` for `customer` users.

- [x] **Step 1: Implement** `statusWords` and update the three pages. `RunPage` shows `NOT_VERIFIED` for `rejected` and `expired` to customers and posts `markSeen` once when it loads an outcome-status run it owns. `QuestionsPage` marks unseen rows with the word "New". `NoticeBanner` fetches `listUnseen` on mount and on `useLocation().pathname` change, lists each outcome with a link, and Dismiss posts `markSeen` for each and clears the list; every failed fetch or mark is swallowed without a visible error and never throws into the router.
- [x] **Step 2: Verify** with the web scripts in `web/package.json` (type-check, lint, build) and `make check-web`; there is no web test runner, so say that in the report. Expected: all pass.
- [x] **Step 3: Check by hand** against a local run if one can be started (an app with fake LLM and judge, a customer, a reviewer): hold a run, expire it with a short `REVIEW_TTL_HOURS` and a direct SQL age change, and see the banner after a page load; report what was and was not checked.
- [x] **Step 4: Commit** `feat: show review outcomes to customers`, then push; mark PR 26 ready only after the whole-branch review.
