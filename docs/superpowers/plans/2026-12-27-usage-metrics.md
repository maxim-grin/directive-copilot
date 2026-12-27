# Usage metrics for Grafana Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let Grafana read usage, cost, timing and helpfulness through views that never expose text or user identity.

**Architecture:** A `metrics` schema of views owned by the migration user; role `metrics_reader` gets USAGE and SELECT on those views only. New columns on `runs`, a `run_passages` table and a `run_votes` table feed the views. Three stacked PRs, one migration each (0009, 0010, 0011).

**Tech Stack:** Postgres 16 + pgvector, Alembic raw SQL, SQLAlchemy `text()`, FastAPI, React + TypeScript, Docker for the restore check.

**Spec:** `docs/superpowers/specs/2026-12-27-usage-metrics-design.md`

## Global Constraints

- Branches: `feat/metrics-views` (exists, PR #95, base `main`), then `feat/metrics-store` (cut from the first, PR base `feat/metrics-views`), then `feat/metrics-vote` (cut from the second, PR base `feat/metrics-store`). Push after every commit. Never merge, tag or deploy; never `gh pr ready` before the owner's checks in the PR's last task.
- Migrations are new revisions only: `0009`, `0010`, `0011`, raw `op.execute` SQL like `0004_runs.py`; each has a working `downgrade`.
- The role: `metrics_reader`, `NOLOGIN`, `default_transaction_read_only = on`, `statement_timeout = '10s'`. No password or LOGIN in the repo.
- Views never expose question text, answer text, quotes, review notes, usernames or user ids.
- `failure_reason` is the error's type name plus ` status N`, or a fixed word. Never an exception message.
- `finished_at` is set only by `finish()`, once. Review, expiry and the stale sweep never touch it. Never use `resolved_at` for durations.
- Threshold for `held_reason` is the one stored in the run's grade.
- Prompt, search and judge code do not change. Evals use `MemoryRuns`; it only accepts the new arguments.
- Every function has type hints and a docstring; test names are full sentences; no test uses the network; Conventional Commits, no body by default.
- Do not run `make eval`.
- Plan checkboxes are ticked by the supervisor only after review is clean.
- **Stop after PR 1 (Task 4's last step) and wait for the owner's review before starting PR 2.**

## Review Focus

- A customer asks `GET` for another customer's run: no `sections` and no vote of the other user in the reply (tests in Task 8 and 11).
- A vote arrives for a run still `pending_review`, `rejected`, `failed` or `expired`: refused (Task 10).
- Two votes at once on one run: one row remains (Task 9, upsert test).
- A run with no usage rows: cost null and `cost_unknown` true, `seconds_to_answer` null (Task 2).
- `finish()` called twice (hold, then `_fail`): no duplicate passages, reason kept (Task 6).

---

## PR 1: views and role (branch `feat/metrics-views`)

### Task 1: Role file and migration 0009 role part

**Files:**
- Create: `copilot/metrics_role.sql`, `copilot/migrations/versions/0009_metrics_views.py`, `tests/test_metrics_role_integration.py`

**Interfaces:**
- Produces: revision `0009` (down `0008`) with role creation inlined (not read from the file); `metrics_role.sql` idempotent: `DO $$ … IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'metrics_reader') THEN CREATE ROLE metrics_reader NOLOGIN; END IF; END $$;` then two separate statements, `ALTER ROLE metrics_reader SET default_transaction_read_only = on` and `ALTER ROLE metrics_reader SET statement_timeout = '10s'`. `NOLOGIN` appears only in `CREATE ROLE`, never in an `ALTER ROLE`: the runbook's test restore runs on the live server, and an `ALTER ROLE … NOLOGIN` would lock Grafana out. The combined `ALTER ROLE … NOLOGIN SET …` form is a syntax error in Postgres 16.

- [x] **Step 1:** Write `test_role_file_and_migration_give_the_same_role_settings`: on a fresh server (`server` fixture, use `execute_on_server`), run the file twice (idempotent, no error) and read `rolconfig`, `rolcanlogin`, `rolsuper`; then drop the role, migrate to `0009`, read the same; assert equal and equal to the spec values. Also `test_role_file_and_migration_keep_login_and_password_on_an_existing_role`: give the role `LOGIN` and a password, run the file and then the migration again, then connect as the role with the same password and assert `rolcanlogin` is still true.
- [x] **Step 2:** Run `uv run pytest tests/test_metrics_role_integration.py -m integration`; expect FAIL (no file).
- [x] **Step 3:** Write the file and the migration's role statements (same effect, own text). The role is cluster-wide: `downgrade` drops the schema but leaves the role (other databases may use it); say so in the docstring.
- [x] **Step 4:** Run the test; expect PASS. Commit `feat: create the metrics_reader role`.

### Task 2: Views, grants, privacy and access tests

**Files:**
- Modify: `copilot/migrations/versions/0009_metrics_views.py`
- Create: `tests/test_metrics_views_integration.py`

**Interfaces:**
- Produces: schema `metrics`; `metrics.runs(id, created_at, status, answerable, off_topic, was_held, held_reason, review_decision, seconds_to_answer, input_tokens, output_tokens, cost_usd, cost_unknown)`; `metrics.usage(run_id, created_at, node, kind, model, input_tokens, output_tokens, cost_usd)`. `GRANT USAGE ON SCHEMA metrics`, `GRANT SELECT` on both views only.

- [x] **Step 1:** Tests, each failing first:
  - `test_runs_view_marks_held_reasons_in_the_agreed_order`: rows built through `SqlRunStore` or raw INSERT with grades covering: quote check (`checks_ok` false), supported 0.1 with on_topic null → `supported`, supported 0.9 with on_topic null → `no verdict`, on_topic below threshold → `on topic`, confidence at or above threshold → `was_held` false and reason null; a grade with `threshold` 0.5 stored while the app setting differs proves the stored one is used.
  - `test_runs_view_off_topic_accepts_straight_and_curly_apostrophes_and_older_refusals_do_not_match`; plus `test_migration_off_topic_sentence_is_the_first_sentence_of_the_graph_reply` (import `_OFF_TOPIC_ANSWER`, read the sentence from the migration module constant).
  - `test_seconds_to_answer_uses_first_usage_not_resolved_at` and null with no usage; `test_cost_is_unknown_without_usage_or_with_any_null_cost`.
  - `test_reader_sees_no_marker_in_any_view`: one marker string per field in question text, draft, final_answer (with a citation quote), grade, review note and edited answer, username, and every text/jsonb column of every checkpoint table (list via `information_schema.columns`); read all views in `metrics` as the reader; assert no cell contains a marker. Plus `test_each_view_has_exactly_its_agreed_columns` with the two column lists above.
  - `test_reader_is_refused_on_every_table_in_public`: list `pg_tables WHERE schemaname='public'`; SELECT each as the reader, expect `InsufficientPrivilege`; then `SET default_transaction_read_only = off` and try INSERT/UPDATE/DELETE on `runs` and on `metrics.runs`, expect refusal. Test logins: `ALTER ROLE metrics_reader LOGIN PASSWORD '…'` inside the test only.
- [x] **Step 2:** Run; expect FAIL.
- [x] **Step 3:** Add the schema, views and grants to the migration. Syntax to try (not yet run; the tests decide): held reason as one `CASE` over `(grade->>'supported')::float` and `(grade->>'threshold')::float`; `off_topic` as `final_answer->>'answer' ~ '^Sorry, I can(''|’)t help with that\.'`; cost via `LEFT JOIN LATERAL` over `llm_usage`; `review_decision` from `reviews.decision` only. `downgrade` drops views then schema.
- [x] **Step 4:** Run; expect PASS. Commit `feat: add Grafana views over runs and usage`.

### Task 3: Restore check, its own target

**Files:**
- Create: `tools/restore_check.sh`; Modify: `Makefile` (target `restore-check`, in `.PHONY` and help style), `README.md` later in Task 4.

- [x] **Step 1:** Script (container names `feat-metrics-views-*`, the pinned image `pgvector/pgvector:0.8.7-pg16@sha256:484e838076e04939d27d3e176e91c86eea96236126023be8d3059761122e579f`, trap removing containers and temp files): server A migrates with `copilot.migrate`, dumps `-Fc`; server B fresh restores with the runbook's exact `pg_restore --exit-on-error`; expect failure without the role file, success after piping `copilot/metrics_role.sql` into `psql`; as the reader read both views and check `rolconfig`. Exit non-zero on any wrong outcome.
- [x] **Step 2:** Run `make restore-check`; expect exit 0 and a printed line per case. Time it. If it is about a minute or less, add a CI job; otherwise leave it out and say so in the PR.
- [x] **Step 3:** Confirm `make test` does not run it. Commit `test: check a restore onto a fresh server`.

### Task 4: README restore runbook, PLAN, ADR 0038

**Files:** Modify `README.md`, `PLAN.md`; Create `docs/decisions/0038-usage-metrics-through-views.md` (template in `docs/decisions/template.md`).

- [x] **Step 1:** README: new section "Restore from a backup": one-off pod steps from the ingest plan, with the role file piped in before `pg_restore`: `kubectl -n directive-copilot exec -i <pod> -- psql -v ON_ERROR_STOP=1 -d postgres -f - < copilot/metrics_role.sql`; the note that LOGIN and the password do not come back (set by hand from Vault); that the `copilot` user is the image's `POSTGRES_USER`, a superuser, so it can create roles (no caveat needed). README line 44 and PLAN lines 26, 178, 247–248, 309, 335, 339: Grafana replaces `/costs`; infrastructure cost stays planned.
- [x] **Step 2:** ADR 0038, Status Accepted: views not copies; role and grants; restore evidence from the spec; covers all three PRs. Run `make lint` and the repo's doc checks; expect PASS.
- [x] **Step 3:** Run `make test`, `make test-integration` (needs `DATABASE_URL`), `make lint`. Commit `docs: describe the metrics views and the restore steps`.
- [x] **Step 4:** Whole-branch review (done, no blocking findings), fixes applied.

The owner reviews PR 1 before PR 2 starts, then runs `gh pr ready 95` or tells me to; the PR stays draft until then. Remove the local test container `feat-metrics-views-db` before that. The owner merges.

---

## PR 2: store what is missing (branch `feat/metrics-store`)

Cut from `main` after PR 1 merged; `gh pr create --draft` (base `main`) once the first commit lands. Owner ruling: in `metrics.runs`, `was_held` is true or false for every run with a grade and NULL only for a run without one (`held_reason` stays NULL when not held).

### Task 5: Migration 0010 and recreated views

**Files:** Create `copilot/migrations/versions/0010_run_metrics.py`, `tests/test_metrics_store_integration.py`.

**Interfaces:**
- Produces: `runs.finished_at timestamptz`, `search_seconds`, `answer_seconds`, `grade_seconds` (`double precision`), `failure_reason text`; table `run_passages(run_id bigint REFERENCES runs, rank int, chunk_id bigint, directive text, section text, PRIMARY KEY (run_id, rank))`; `metrics.runs` recreated with `finished_at` for `seconds_to_answer` (else first usage), the three step columns and `failure_reason`; new `metrics.passages(run_id, rank, directive, section)`; both granted again.

- [x] **Step 1:** Tests: `test_reader_can_still_read_runs_after_migration_0010` (migrate 0009 → 0010, read as reader); `test_reader_reads_passages_view`; `test_seconds_to_answer_prefers_finished_at`; reuse Task 2's privacy and column-list tests, updated to the new columns (the passages view too).
- [x] **Step 1b:** `test_graded_run_is_always_held_or_not_held`: runs whose grade lacks `confidence` or `threshold` (and a grade with both) give `was_held` true/false, never NULL; a run with no grade gives NULL. Check `copilot/graph.py` for how routing treats a missing confidence and make the view agree.
- [x] **Step 2–4:** Fail, write the migration (`DROP VIEW` then `CREATE VIEW`, then `GRANT SELECT` again; `downgrade` restores the 0009 view and grants), pass. Commit `feat: store step times and passages per run`.

### Task 6: Metrics save in its own transaction

**Files:** Create `copilot/metrics.py`; Modify `copilot/runs.py` (`PipelineRuns.finish`, `SqlRunStore.finish`, `expire_stale`), `copilot/evals/runner.py` (`MemoryRuns.finish`), `tests/fake_runs.py`.

**Interfaces:**
- Produces in `copilot/metrics.py`: `@dataclass(frozen=True) class PassageRef: rank:int; chunk_id:int; directive:str; section:str`; `@dataclass class RunMetrics: search_seconds, answer_seconds, grade_seconds: float|None; failure_reason: str|None; passages: tuple[PassageRef,...]`.
- `finish(self, run_id, status, draft, final_answer, usage, grade=None, metrics: RunMetrics | None = None) -> None` on the Protocol, `SqlRunStore`, `MemoryRuns` (ignores it) and the fake.

- [x] **Step 1:** Tests (integration unless noted):
  - `test_a_failing_metrics_write_still_stores_the_answer_and_usage`: add a `CHECK (search_seconds < 0)` constraint in the test database so the metrics UPDATE really fails in Postgres; assert `finish()` does not raise and `runs.status`, `final_answer` and `llm_usage` rows are stored; the log has the error type only (`caplog`, no message text).
  - `test_finishing_twice_replaces_passages_and_keeps_the_failure_reason`: hold-style call with passages, then a failed-style call with a reason and no passages: passages unchanged, reason set, `finished_at` equals the first call's; reverse order and same-passages-twice give no duplicate rows.
  - `test_expiry_and_stale_sweep_never_set_finished_at` and `test_stale_sweep_stores_the_stale_run_reason`.
  - Unit: `test_memory_runs_accepts_metrics_and_stores_nothing`.
- [x] **Step 2:** Run; expect FAIL.
- [x] **Step 3:** `SqlRunStore.finish` commits the answer and usage as today, then in `get_engine(self._url).begin()` runs: `UPDATE runs SET finished_at = COALESCE(finished_at, now()), search_seconds = COALESCE(:s, search_seconds), … failure_reason = COALESCE(failure_reason, :reason)`; passages: `DELETE FROM run_passages WHERE run_id = :id` then insert, only when the call carries passages. Wrap in `try/except Exception` that logs `type(exc).__name__` only. `expire_stale` sets `failure_reason = 'StaleRun'` and leaves `finished_at` alone.
- [x] **Step 4:** Run; expect PASS. Commit `feat: save run metrics apart from the answer`.

### Task 7: Time the steps and name the failures in the graph

**Files:** Modify `copilot/graph.py` (`_retrieve`, `_answer`, `_grade`, `_respond`, `_hold`, `_fail`), `tests/test_graph.py`, `tests/test_graph_review.py`.

- [x] **Step 1:** Tests with the fake LLM and judge: `test_answered_run_passes_step_times_and_ranked_passages_to_finish` (ranks start at 1 in search order; section and chunk id from `Passage`); `test_failed_run_stores_the_steps_that_ran`; `test_invalid_draft_after_two_attempts_stores_invalidmodeloutput`; `test_failed_reason_is_the_type_name_and_status_never_the_message` (an exception whose message holds a fake database URL).
- [x] **Step 2:** Run; expect FAIL.
- [x] **Step 3:** A `RunMetrics` collector made beside the `UsageTracker` and carried in `config["configurable"]`; `_retrieve` gains a `config` argument. `UsageTracker` is built in `copilot/graph.py` around line 271; create the `RunMetrics` collector there, next to it. Use `time.monotonic()`. `_fail` builds the reason with the same string as its log line and passes `metrics=`. Prompt, search and judge are untouched; `make test` includes the prompt tests unchanged.
- [x] **Step 4:** Run `make test`; expect PASS. Commit `feat: time each step and record why a run failed`.

### Task 8: Sections for admins on the run page

**Files:** Modify `copilot/routes/runs.py` (`RunOut`, `_detail`, `get_run`), `copilot/runs.py` (`Run.passages` read via `get`/`_select`), `web/src/pages/RunPage.tsx`, `web/openapi.json` (`make api-types`), tests `tests/test_routes_runs.py`, `web/tests/`.

**Interfaces:** `RunOut.sections: list[SectionOut] | None` where `SectionOut(directive: str, section: str)`; omitted for non-admins with `response_model_exclude_none` on that field or a separate admin model; verify the key is absent in the customer JSON.

- [x] **Step 1:** Tests: `test_admin_sees_the_sections_search_found`; `test_customer_response_has_no_sections_key`; `test_other_customers_run_is_not_found`; a `node --test` test of the plain function `canSeeSections(role)` in `web/src/voteRules.ts`'s sibling `web/src/sections.ts`; no component test.
- [x] **Step 2–4:** Fail, implement, `make test`, `make check-web`; pass. Commit `feat: show admins the sections search found`.
- [x] **Step 5:** Whole-branch review and fixes. `gh pr ready` is held until the owner reviews PR 2 (owner asked to stop after it).

---

## PR 3: "Was this helpful?" (branch `feat/metrics-vote`)

Cut from `feat/metrics-store`; draft PR base `feat/metrics-store`.

### Task 9: Migration 0011, votes store, view columns

**Files:** Create `copilot/migrations/versions/0011_run_votes.py`, `copilot/votes.py`, `tests/test_votes_integration.py`.

**Interfaces:** table `run_votes(run_id bigint PRIMARY KEY REFERENCES runs, helpful boolean NOT NULL, reason text CHECK (reason IN ('wrong','no_answer','hard_to_read')), updated_at timestamptz NOT NULL DEFAULT now(), CHECK (reason IS NULL OR helpful = false))`; no user column, no grant. `metrics.runs` recreated with `helpful`, `helpful_reason` and granted again. `copilot/votes.py`: `class Vote(BaseModel)`-free dataclass `Vote(helpful: bool, reason: str | None)`; `SqlVotes.put(run_id, vote) -> None` (upsert) and `get(run_id) -> Vote | None`.

- [ ] **Step 1:** Tests: `test_second_vote_replaces_the_first`, `test_reason_with_a_yes_vote_is_refused_by_the_table`, `test_two_concurrent_votes_leave_one_row`, `test_reader_can_still_read_runs_after_migration_0011`, `test_reader_is_refused_on_run_votes` (Task 2's list-all-tables test already covers it; confirm it now lists the new table), privacy and column-list tests updated.
- [ ] **Step 2–4:** Fail, write, pass. Commit `feat: store helpful votes`.

### Task 10: Vote API

**Files:** Modify `copilot/routes/runs.py`, `copilot/routes/deps.py`, `tests/test_routes_runs.py`, `web/openapi.json`.

**Interfaces:** `PUT /api/runs/{run_id}/vote` body `{helpful: bool, reason: "wrong"|"no_answer"|"hard_to_read"|null}`, returns 204; `RunOut.vote: VoteOut | None` shown to the owner and to admins.

- [ ] **Step 1:** Tests: customer votes on own `answered`, `approved`, `edited` runs (a "couldn't find" reply included) → 204; refused (409) for `running`, `pending_review`, `rejected`, `failed`, `expired`; another customer's run → 404; admin → 403; reason with `helpful` true → 422; a changed vote replaces; unauthenticated → 401.
- [ ] **Step 2–4:** Fail, implement (customer role dependency as `ask` does), `make test`; pass. Commit `feat: let customers vote on a released answer`.

### Task 11: Vote controls and admin display

**Files:** Create `web/src/HelpfulVote.tsx`; Modify `web/src/pages/RunPage.tsx` and wherever `AnswerCard` is shown after an ask (`AskPage.tsx`), `web/src/styles.css`, `web/tests/`.

- [ ] **Step 1:** The repo has only pure-function tests (`node --test web/tests/*.test.mjs`) and gets no component test library. Put the rules in plain functions in `web/src/voteRules.ts` and test those: `canVote(role, status, isOwner) -> boolean` (customer, own run, status `answered`, `approved` or `edited` only), `showVoteToAdmin(role, vote) -> boolean`, `voteLabel(vote) -> string`, and `reasonOptions` with the three labels "It's wrong", "It didn't answer my question", "Hard to understand" in order. The same style for `canSeeSections(role)` in Task 8, replacing its web test. Rendering, keyboard (Tab, Space, Enter, arrow keys in the radio group) and screen-reader names are checked by hand in Step 5, and the PR description says so.
- [ ] **Step 2–4:** Fail, implement with native `<button>` and `<fieldset><legend>`; follow `web/DESIGN.md` as it is today (dark band, orange buttons, `--accent` links); read it first; pass.
- [ ] **Step 5:** `make check-web`; then in the production build (`npm run build` and serve `dist`), at 390 and 1280 px, light and dark, take four screenshots and look at each; check focus rings and screen-reader names in the accessibility tree. Commit `feat: add a helpful vote under answers`.

### Task 12: Final checks

- [ ] **Step 1:** `make test`, `make test-integration`, `make lint`, `make check-web`, `make restore-check`; README and PLAN note the vote and the `metrics.runs` columns; read every output before claiming a pass (`superpowers:verification-before-completion`).
- [ ] **Step 2:** Review, fix, `gh pr ready`. Clean up: containers, scratch files. Owner merges bottom up.
