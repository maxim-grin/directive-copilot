# Hold and resume: design

Stage 1 of three. A held run pauses in the graph at `interrupt()`, a reviewer
lists the queue and resolves a run with approve, edit or reject, and the
graph resumes and stores the outcome. Stage 2 adds expiry and the customer's
notice; stage 3 adds the review queue page. Release after all three.

## Intent

Grading already ends a low-confidence run `pending_review` with nothing
released, but nothing can resolve it. The demo's claim is human-in-the-loop on
LangGraph: a paused graph resumed by a reviewer, not a status flag.

## Evidence

Nothing is measured: held rates need the eval set, and no checkpointer has run
here. Read from the code, 2026-12-07:

- `runs.thread_id uuid` is stored per run and unused; `runs.resolved_at` and
  the statuses `approved`, `edited`, `rejected` exist (migration 0004).
- A held run's draft, grade and usage rows are stored by `Pipeline._respond`
  before the graph ends; `final_answer` is null.
- `langgraph` 1.2.25 and `langgraph-checkpoint` 4.3.2 are locked;
  `langgraph-checkpoint-postgres` is not.
- The run detail releases `final_answer` only when status is `answered`
  (`copilot/routes/runs.py:178`), and `RunPage.tsx:40` shows it only then.

## Goals

- Graph: `grade -> hold -> review -> respond_review`, taken only when held.
- `GET /api/reviews`, `POST /api/reviews/{run_id}`, a `reviews` table.
- The asker sees an approved or edited answer on the run detail and run page.
- An ADR for the checkpointer and its tables.

## Non-goals

Expiry, `expired`, `seen_at`, the notice on reload (stage 2). The review page
and the reviewer's home (stage 3). Customer text for held or rejected runs.
Re-grading after an edit. Cleaning up old checkpoints.

## Approaches

- **Real `interrupt()` with `PostgresSaver` (chosen).** Matches PLAN and the
  demo's claim; state survives restarts and replicas. Costs a dependency and
  tables outside Alembic.
- **No graph resume; a store method writes the outcome.** No dependency, far
  less code, but the demo claim becomes "a review queue". Rejected by the owner.

## Design

**Graph.** After `grade`, a held run goes to three nodes, anything else to
`respond` as now:

1. `hold`: stores `pending_review` with draft, grade and all usage rows
   (`RunStore.finish`, as `_respond` does today for held runs).
2. `review`: only `return {"decision": interrupt({"run_id": run_id})}`.
3. `respond_review`: writes the outcome with `RunStore.resolve` (below).

LangGraph re-runs an interrupted node from its start on resume, so `review`
must hold nothing but the `interrupt()`: put anything with a side effect in
`hold` or `respond_review`, or a resume stores usage twice. After a resume the
tracker is gone, so `respond_review` never touches usage.

**Checkpointer.** `PostgresSaver` on `DATABASE_URL` (the SQLAlchemy `+psycopg`
suffix removed), thread id = `runs.thread_id`, passed into `Pipeline`. Unit
tests pass `InMemorySaver`; it shares the serializer, so it also proves
`Draft`, `Passage` and `Grade` serialize. `saver.setup()` runs
twice, both idempotent: in migration 0006, so a bare `alembic upgrade head`
also creates the checkpoint tables, and in `copilot.migrate` after Alembic, so
a `langgraph-checkpoint-postgres` upgrade applies the library's new steps.
0006 opens its own connection from the Alembic URL; its downgrade does nothing
and leaves the tables. The ADR records that the library owns these tables'
schema, not our migrations.

**Store.** Migration 0005 creates
`reviews(id, run_id unique references runs, decision check in (approve, edit,
reject), edited_answer, note, reviewer_id references users, created_at)`.
`RunStore.resolve(run_id, reviewer_id, decision, edited_answer, note, status,
final_answer) -> bool` inserts the review and updates the run
(`resolved_at = now()`) in one transaction, guarded `WHERE status =
'pending_review'`; it returns `False` when the run was already resolved. That
guard arbitrates two reviewers. `RunStore` also gains `pending()` (oldest first)
and `thread_id(run_id)`.

**Outcomes.** Approve: status `approved`, `final_answer` is the draft with
sources. Edit: `edited`, same but the answer text is the reviewer's. Reject:
`rejected`, `final_answer` null. A released answer keeps only citations that
pass the deterministic check (retrieved chunk, exact quote): a held draft may
hold a forged one, and approving must not launder it.

**API.** Both routes need role `reviewer`.
- `GET /api/reviews`: `[{run_id, question, created_at, answer, citations
  (each with `valid`), grade: {confidence, supported, on_topic, checks_ok}}]`,
  oldest first.
- `POST /api/reviews/{run_id}`: `{decision, edited_answer?, note?}`.
  `edit` needs a non-blank `edited_answer`; the others forbid it (422). 404
  for an unknown run, 409 if not `pending_review` or lost the race. Returns
  `{run_id, status}`. `Pipeline.review(run_id, reviewer_id, ...)` resumes with
  `Command(resume=...)`, tracing off.
- Run detail and run list release the answer for `answered`, `approved` and
  `edited`; `RunPage.tsx` shows it for the same three.

## Constraints

- Graph code never imports FastAPI; no secret or reply text in logs or errors.
- Costs stay stored when written: resume adds no usage rows.
- The question, chunks and draft sit in checkpoint tables, same database and
  access as `runs`.
- A change that adds an architectural decision adds an ADR (`0013`).

## Left to the builder

Serializer allowlist if LangGraph requires one; pool versus one connection
for the saver; response field names beyond those above; the web test style.

## Tests

Unit, `InMemorySaver`, fake judge: a held ask pauses (status `pending_review`,
usage stored once) and `review` resumes it for each decision; resume does not
duplicate usage; a second resolve returns 409; a forged citation is dropped on
approve; `edit` without text is 422; a customer or admin gets 403 on both
routes; the owner sees `approved` and `edited` answers, a rejected run shows
none. Integration (local Postgres): an empty database has the checkpoint tables after a bare Alembic upgrade and after `copilot.migrate`, and a second run changes nothing (the rebuild case), a run resumes
from a saver rebuilt after a restart, and `resolve` races return one winner.
