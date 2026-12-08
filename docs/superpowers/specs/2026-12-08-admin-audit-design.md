# Admin audit of reviews: design

Oversight only: an admin page to see how held answers were decided. The
export of reviews as evidence for an eval set is not part of this; it comes
after the evals exist. Written after stage 3b (the review queue page) and
built after it merges, because both touch `copilot/routes/reviews.py` and the
reviewer's decision shapes.

## Intent

A reviewer decides what a customer is allowed to see, and nobody can check
those decisions. The owner wants an admin to be able to see them: who decided
what, how the draft became the released answer, and what the reviewer wrote
about it. The page is for a person reading, not for a script.

## Evidence

Read from the code on `main`, 2026-12-08:

- `reviews` (migration 0005): one row per resolved run (`run_id` unique):
  `decision` (approve, edit, reject), `edited_answer`, `note`, `reviewer_id`,
  `created_at`. Nothing reads it.
- `runs.draft` (the held answer and its citations, each with `valid`, source
  and chunk text), `runs.grade` (confidence, `supported`, `on_topic`,
  `checks_ok`), `runs.final_answer` (what was released: the kept citations and
  the answer, or `null` for a reject), `runs.created_at` and `runs.resolved_at`
  all survive a resolve; `resolve` only updates status, `final_answer` and
  `resolved_at` (`copilot/runs.py`).
- Which citations a reviewer dropped is not stored as such, but follows from
  comparing `draft.citations` with `final_answer.citations`.
- A run that expires has `status = 'expired'`, `resolved_at` set and no
  `reviews` row: nobody decided it. Admins can already see all runs and their
  status at `/questions` and `/runs/:id`, which show the customer-facing view
  only.
- The `note` is internal. The run detail routes serve customers and admins and
  carry no note; that must stay true.
- `/api/admin/*` is admin-only through a router dependency
  (`copilot/routes/admin.py`); the web has `/admin/users` as its one admin
  page.
- The 3b queue's cursor is a keyset on `(created_at, id)`, strict and
  validated (`copilot/routes/reviews.py`); the audit list follows the same
  pattern.

## Goals

- An admin lists decisions, newest first, a page at a time, filterable by
  reviewer and by decision, and sees per-reviewer counts of approve, edit and
  reject for the current filter.
- An admin opens one decision and sees the question, who asked it, the held
  draft with its citations and the judge's grade, the decision, the reviewer,
  the note, the edit (if any) beside the draft, the released answer with the
  citations it carried, the citations that were dropped, and how long the run
  waited.
- Runs nobody decided (expired) are visible too, labelled as such.

## Non-goals and anti-goals

- The export for evals; charts; trends over time; reviewer scores.
- Editing or reverting a decision; any write.
- Chunk text on this page (the reviewer needed it to judge; the auditor reads
  the decision, not the source).
- Anti-goal: the note, the edited text, or any reviewer field reaching a
  customer, or a reviewer, or `GET /api/runs*`.
- Anti-goal: the page implying a reviewer's call is right or wrong; it shows
  what was decided and what changed.

## Approaches

- **Where the data comes from.** (a) Join `reviews` with `runs` and `users` at
  read time: nothing is copied, and the held draft is immutable so the view is
  stable. (b) A separate audit table: duplicates data and drifts. **Chosen:**
  (a).
- **Dropped citations.** (a) Store them at decision time: a migration for data
  derivable today. (b) **Chosen (my call):** derive by comparing the draft's
  and the released answer's citations on `(directive, section, edition,
  quote)`; no migration. Cost: if a re-ingest changes nothing in those fields
  the match is exact, since both copies were stored at hold and release time.
- **Expired runs.** (a) Leave them out: an admin could not see what nobody
  reviewed. (b) **Chosen (my call):** a decision filter value `expired`
  returns expired runs, with no reviewer and no note, labelled "Expired
  without review".
- **Counts.** (a) A separate stats endpoint. (b) **Chosen (my call):** counts
  by reviewer and decision computed over the same filter and returned beside
  the list page; no new endpoint.

## Design

- `GET /api/admin/reviews`: filters `reviewer` (username) and `decision`
  (`approve`, `edit`, `reject`, `expired`), `limit` (default 20, max 50) and
  an opaque `cursor`; newest first by `(decided_at, run_id)` where
  `decided_at` is the review's `created_at` (or the run's `resolved_at` for an
  expired run); keyset paging with a validated, tz-aware cursor, a malformed
  one a 422 with a fixed body (the 3b rules, shared code if it exists then).
  Response `{items, total, counts, next_cursor}`. An item: run id, question,
  asked by, reviewer (or none), decision, decided time, judge confidence,
  citations dropped (count), has a note.
- `GET /api/admin/reviews/{run_id}`: the full record described under Goals;
  404 for an unknown run or a run still `pending_review` (nothing to audit
  yet), not 409.
- Both are admin-only through the existing router dependency; a reviewer or
  customer gets 403. No new reviewer-side or customer-side field.
- Web: `/admin/reviews` (list, filters, per-reviewer counts, "Load more") and
  `/admin/reviews/:id` (the record: draft above, decision, edited text, released
  answer, dropped citations, note); a header link "Reviews" for admins only.
  Everything is text; the note and edited text are rendered as text with
  line breaks preserved.
- `PLAN.md` routes and API table gain these; an ADR is needed only if the
  derivation of dropped citations is judged an architectural choice (builder's
  call; likely not).
- `make api-types` regenerates the client types.

## Constraints

- No `chunk_text`, no note or edited text in any response outside
  `/api/admin/reviews*`.
- Graph code never imports FastAPI; type hints and docstrings on every
  function; full-sentence test names; no plan references in code; the web gate
  is type-check, lint and build.
- Queries are read-only and bounded by the page size; the counts query must not
  scan unbounded history per request in a way that matters at demo scale
  (builder's judgment; note the cost in the code).

## Left to the builder

The SQL shape (one query or two); the cursor encoding (reuse the 3b one if it
can be shared without coupling the files); page layout and wording; whether
`counts` covers the whole filter or the loaded page (the whole filter).

## Tests

Backend: list newest first and paged without skips; each filter; `expired`
returns expired runs with no reviewer and no note; counts match the filter;
malformed cursor 422; admin only (reviewer and customer 403, logged out 401);
detail shows draft, edit, released answer, dropped citations, note and wait
time; a reject has no released answer; a draft held before stage 3a (no
`valid`, no source keys) still opens; 404 for an unknown or pending run; and a
guard that `GET /api/runs*` and the reviewer's endpoints never contain a note.
Web: type-check, lint, build, and the page shown by hand against a local app if
one can be started, reported with what was not checked.
