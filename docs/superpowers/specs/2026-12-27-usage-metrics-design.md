# Usage metrics for Grafana: design

Three stacked PRs, merged bottom up by the owner. One decision record
(`docs/decisions/0038-…`, written in PR 1) covers all three. Migrations 0009,
0010 and 0011, one per PR. Nothing is merged, tagged or deployed from here.

## Why

The owner wants to see in Grafana how the app is used: how many questions, how
many held, how long answers take, what they cost, whether users found them
helpful. Today that means reading `runs` and `llm_usage` by hand. Grafana must
be able to read usage without ever being able to read what people asked or what
the app answered.

## Evidence

- **Restore breaks on a fresh server, measured.** In Docker on the pinned
  `pgvector/pgvector:pg16` image (digest `484e8380…`), a `-Fc` dump of a database
  holding a `metrics` view and `GRANT … TO metrics_reader` was restored with
  `pg_restore --exit-on-error` into a second, fresh server. Without the role:
  `ERROR: role "metrics_reader" does not exist`, exit 1. With the role created
  first: exit 0, and `metrics_reader` read the view. After the restore the role's
  settings (`rolconfig`) were empty: roles and their settings are not in a
  per-database dump, so read-only and the timeout are lost on restore.
- **Not measured:** row counts, run durations and failure rates on the cluster.
  The kube context here is `none` and the guard hook blocks `kubectl`, so none of
  it was queried. Nothing below depends on those numbers; the views will show them
  once deployed.

## Goals

- Grafana reads two views and one more (`metrics.passages`) and nothing else.
- Views never carry question text, answer text, quotes, review notes, usernames
  or user ids.
- A failure in saving metrics never costs the user their answer.
- A fresh-server restore works with one documented step.

## Non-goals

- No `/costs` page: Grafana replaces it (README and PLAN say so). Infrastructure
  cost stays planned.
- No free-text feedback. No dashboards in the repo. No login or password for the
  role: the owner sets them by hand from Vault.
- No change to the prompt, search or judge. Evals stay read-only.

## Approaches

1. **Views over new columns and tables, in a `metrics` schema; role granted on
   views only.** Chosen. The view owner (the migration user) reads the base
   tables, so the role needs no table grant and cannot read `questions`, `runs`,
   `reviews` or `users`.
2. Copy rows into a separate metrics database. Rejected: a second database to
   back up and keep in step, for no extra safety the views do not give.
3. Grant the role column-level SELECT on base tables. Rejected: one new column
   holding text later is exposed by mistake; a view lists what is exposed.

## PR 1: views and role (migration 0009)

**Role.** `metrics_reader`, `NOLOGIN`, `default_transaction_read_only = on`,
`statement_timeout = '10s'`; `USAGE` on schema `metrics`, `SELECT` on its views.
Nothing else. The migration creates it if missing and sets the settings.
`copilot/metrics_role.sql` does the same, idempotently (`DO` block with
`CREATE ROLE … NOLOGIN` guarded by `pg_roles`, then two separate
`ALTER ROLE … SET` statements; `NOLOGIN` is never altered on an existing role, so a
test restore on the live server cannot lock Grafana out), and the runbook
runs it before `pg_restore`. The migration inlines its own statements: it must
not depend on a file that may change later. A test runs both on a fresh server
and compares `pg_roles.rolconfig` and the privileges.

**`metrics.runs`**, one row per run: `id`, `created_at`, `status`, `answerable`,
`off_topic`, `was_held`, `held_reason`, `review_decision`, `seconds_to_answer`,
`input_tokens`, `output_tokens`, `cost_usd`, `cost_unknown`.

- `answerable` from `draft`. `off_topic` is true when the stored answer starts
  with the first sentence of the fixed reply, `Sorry, I can't help with that.`,
  with either the straight or the curly apostrophe. Only that sentence is compared,
  and the text itself is not selected. A test ties the migration's copy to the
  first sentence of `_OFF_TOPIC_ANSWER`. Replies written before that wording
  (other refusals) do not match, so they count as "couldn't find"
  (`answerable` false, `off_topic` false). This is a known limit, not a bug.
- `was_held`: grade `confidence < threshold`, with the threshold stored in the
  run's grade, never today's setting. `held_reason`, first match: `quote check`
  (`checks_ok` false); `supported` (a stored supported score below the
  threshold, even when on topic had no verdict); `no verdict` (a score is null);
  `on topic` (on topic score below the threshold). Null when not held.
- `review_decision` from `reviews.decision`; the note and reviewer are not read.
- `seconds_to_answer` = first `llm_usage.created_at` minus `runs.created_at`;
  null with no usage. Never `resolved_at`: it includes the reviewer's time.
- Tokens and cost summed over `llm_usage`; `cost_unknown` when there is no usage
  or any row's cost is null (same rule as `Run.cost_usd`).

**`metrics.usage`**, one row per model call: `run_id`, `created_at`, `node`,
`kind`, `model`, `input_tokens`, `output_tokens`, `cost_usd`. No provider needed.

**Tests** (integration, real Postgres, in `make test`'s integration set):

- *Privacy.* Put a unique marker in every text and JSON field of one run: the
  question, draft, final answer (quotes), grade, the review's note and edited
  answer, the user's name, and the checkpoint rows. Read every view in `metrics`
  as the reader and assert no marker appears in any cell. Also assert each
  view's exact column list, so a new column fails the test until someone
  decides it is safe.
- *Access.* Log in as `metrics_reader` (given a login in the test only). Both
  views read. The reader is refused on every table in the `public` schema,
  found by listing `pg_tables`, not by naming them; the checkpoint tables hold
  question text too. Writes are refused after the reader runs
  `SET default_transaction_read_only = off`, because the grants are the real
  protection and the setting is only a default.
- *Existing login survives:* give the role `LOGIN` and a password, run the file
  and the migration again, and log in with the same password.
- *Role file and migration agree:* both run on a fresh server; `pg_roles.rolconfig`
  and the role's privileges match.
- *Restore proof* (two servers, Docker): kept out of `make test`, in its own
  target, `make restore-check`, backed by a script. It dumps a database with
  the views and grants, restores with the runbook's exact command to a fresh
  server, once without the role file (expects failure) and once with it
  (expects success, the reader reads the views, `rolconfig` restored). Added to
  CI only if it runs in about a minute.

**Runbook.** No live restore runbook exists. The `pg_restore --exit-on-error`
step is only in `docs/superpowers/plans/2026-11-30-ingest.md` (step 4), a plan.
The homelab repo's `backup.sh` only dumps and runs `pg_restore --list`, which
does not fail on a missing role. So no homelab PR is needed. A new README
section "Restore from a backup" holds the one-off pod steps. The role file reaches
the server on stdin, so no file has to be copied into the pod:
`kubectl -n directive-copilot exec -i <pod> -- psql -v ON_ERROR_STOP=1 -d postgres -f - < copilot/metrics_role.sql`,
run before `pg_restore`. A note says `LOGIN` and the password do not come back:
set them again by hand from Vault. The `copilot` user is the image's `POSTGRES_USER`, a superuser, so it can create roles.

## PR 2: store what is missing (migration 0010)

**Columns on `runs`:** `finished_at`, `search_seconds`, `answer_seconds`,
`grade_seconds`, `failure_reason` (text). **Table `run_passages`:** `run_id`,
`rank`, `chunk_id`, `directive`, `section` (section stored with the id, because
a re-ingest changes ids; no foreign key to `chunks` for the same reason).

- `failure_reason` is `"{ErrorType} status {n}"` or `"{ErrorType}"`, built by the
  same code as today's log line (`_fail`). Never the message. Two failures have
  no exception, so they get fixed reasons: `_respond` storing `failed` when the
  draft is `None` after both attempts stores `InvalidModelOutput`, and the stale
  sweep (`expire_stale`) stores `StaleRun`. Expiry of unreviewed runs is not a
  failure and stores none.
- **`finished_at` is when the app's work ended.** Only `finish()` sets it, and
  only once (the first call wins). A review, an expiry or the stale sweep never
  sets or changes it, so it never includes a reviewer's time. A stale run
  has no `finished_at`.
- **`finish()` can run twice for one run:** once for the hold, then from `_fail`
  if the checkpoint write fails. The metrics save is safe for that: passages
  are replaced (delete, then insert, in the metrics transaction) when the call
  carries any, and kept when it carries none; step times and `finished_at` keep
  the first value; `failure_reason` is kept if already set and set if not (the
  second call adds it). Tested with both orders of calls.
- Steps are timed in the graph nodes with a monotonic clock and kept in an object
  next to the usage tracker; `finish()` takes them as one optional argument.
  Failed runs store the steps that ran.
- **Safe saving.** `finish()` writes the answer and usage as now. Metrics go in
  a second, own transaction afterwards. A failure there is logged as the error
  type only and never reaches the caller. A savepoint was weighed and rejected:
  a failed statement inside the one transaction still leaves the code to unwind
  correctly; a separate transaction cannot touch the answer's commit. Cost: a
  crash between the two leaves a run without metrics, which the views show as
  nulls.
- **Test with a real failure:** a Postgres check constraint added by the test on
  a metrics column makes the metrics write fail; the answer and usage rows must
  still be stored and `finish()` must not raise.
- `MemoryRuns` (evals) accepts the new arguments and stores nothing. No
  skip/swallow logic for evals.
- **Views:** `metrics.runs` is dropped and recreated with `finished_at` used for
  `seconds_to_answer` when set (else the first-usage fallback), plus the three step
  times and `failure_reason`; the grant is given again. New `metrics.passages`
  view: `run_id`, `rank`, `directive`, `section`, granted. Test: the reader reads
  `metrics.runs` after 0010.
- **Run page:** `RunOut` gains `sections` (the passages' directive and section),
  filled only for admins; the route builds it only when `caller.role == "admin"`,
  so a customer's response has no such field. The page shows the list to admins.
  Tests at the route level, and web tests of plain functions only: the repo has no component tests and gets no test library; rendering is checked by hand in the production build.

## PR 3: "Was this helpful?" (migration 0011)

- **Table `run_votes`** in `public`: `run_id` primary key, `helpful` boolean,
  `reason` (`wrong`, `no_answer`, `hard_to_read`, or null; only with `helpful`
  false), `updated_at`. No user column. No grant to the reader. There is no
  `metrics.feedback`.
- **API:** `PUT /api/runs/{id}/vote` and a `vote` field on `RunOut` for the
  owner and admins. Customer role only for writing, on their own run only, and only
  when the run's answer was released (`answered`, `approved`, `edited`; this
  includes "couldn't find" replies). Not pending, rejected, failed or expired.
  One row per run; a later vote replaces it (upsert).
- **Views:** `metrics.runs` is recreated with `helpful` and `helpful_reason`;
  grant again; test the reader after 0011.
- **Web:** under the answer, a group "Was this helpful?" with Yes and No buttons
  (`aria-pressed`). After No, a radio group of the three reasons, optional, with
  a status line announced politely. Native controls, full keyboard use, visible
  focus. Admins see the vote on the run page. Checked at 390 and 1280 px, light
  and dark, in the production build, with a screenshot each.

## Constraints from CLAUDE.md

Type hints and docstrings everywhere; tests are full sentences; no test reaches
the network; the graph and ingest code never import FastAPI; no plan references
in code. Migration 0009 to 0011 are new revisions; none is edited later.

## Left to the builder

Exact SQL of the views, the column types, the names of Python helpers and the
React component structure.

## Risks

- `off_topic` copies the reply's first sentence. If it changes, a new migration
  must recreate the view; the tie test fails first. Older refusals count as
  "couldn't find".
- Timings measure wall time of each node, including model and database waits.
