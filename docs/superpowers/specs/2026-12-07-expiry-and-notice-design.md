# Expiry and the customer's notice: design

Stage 2 of three. A held run nobody reviews ends as "couldn't verify" after a
time limit, and a customer learns of any review outcome on their next page
load. Stage 3 adds the review queue page. Release after all three.

## Intent

Stage 1 lets a reviewer resolve a held run, but a customer whose run is never
reviewed waits forever, and one whose run is reviewed learns of it only by
opening the Questions list. The owner chose expiry for the no-reviewer case
and a notice on reload, with no polling and no push.

## Evidence

Nothing measured: how long reviewers take needs real use. Read from the code,
2026-12-07:

- `expire_loop` (`copilot/cleaner.py`) already runs `RunStore.expire_stale`
  every 60 s from the app lifespan; it touches only `running` runs.
- `runs.status` has a CHECK without `expired`; `runs` has no `seen_at`.
- `RunStore.pending()` reverses `_select`'s newest-first order instead of
  ordering in SQL (deferred from stage 1).
- A run held when its checkpoint write failed ends `failed` (stage 1), but a
  database outage inside that handler can leave a `pending_review` run with no
  checkpoint; nothing resumes it.
- The reviewer's note is stored in `reviews` and appears in no customer
  response.

## Goals

- `expired` status; a sweep that expires `pending_review` runs older than
  `REVIEW_TTL_HOURS` (default 72).
- `runs.seen_at`; unseen review outcomes listed for their owner; marked seen on
  open or dismiss.
- A banner on app load and on route change for customers.
- Fixed customer wording for `rejected` and `expired`; admins see the real status.
- ADR 0014 for the expiry policy.

## Non-goals

The review queue page (stage 3). Push, email or any polling. Showing the
reviewer's note to customers, and an admin view of reviews. Re-asking an expired question for the customer.
Per-user or per-question TTLs. Cleaning up checkpoints.

## Approaches

- **Extend the existing cleaner loop (chosen).** One more store call per tick;
  no new process, and it also resolves a `pending_review` run left with no
  checkpoint.
- **A Kubernetes CronJob.** Runs without a web replica, but adds a manifest
  and a second place for the same rule. Rejected: the loop is already there.
- **Notice by server push or polling.** Rejected by the owner: no loops.

## Design

**Migration 0007.** Replace the `runs.status` CHECK to add `expired`
(drop and re-add by its real constraint name, read from the database or
migration 0004); add `runs.seen_at timestamptz` (null). `Status` and the
generated API types gain `expired`.

**Expiry.** `RunStore.expire_unreviewed(ttl: timedelta) -> int` does
`UPDATE runs SET status = 'expired', resolved_at = now() WHERE status =
'pending_review' AND created_at < now() - :ttl` and returns the row count.
The `WHERE status = 'pending_review'` guard is what `resolve` uses too, so a
reviewer and the sweep cannot both win a run. The sweep never touches the
graph; a checkpoint left at `review` is harmless, because `Pipeline.review`
reads the run first and raises `NotResumable` for any status but
`pending_review` (409). The TTL counts from `created_at`: ask time is seconds,
and there is no separate held-at time. `expire_loop(runs, database_url,
review_ttl, interval)` calls both sweeps and logs each failure without the
password, as now. `REVIEW_TTL_HOURS` is a `PositiveInt` setting.

**Seen.** `Run.seen_at`. Outcomes that "came out of review" are the statuses
`approved`, `edited`, `rejected` and `expired`; a normal `answered` run never
raises a notice.
- `GET /api/runs?unseen=true` (customer): the caller's own runs in those
  statuses with `seen_at` null, newest first; an admin gets an empty
  list, and a reviewer keeps the 403 `/api/runs` already gives them.
- `POST /api/runs/{run_id}/seen`: the owner only (another's id is 404, as
  `get_run`); sets `seen_at = now()` where null and returns 204; repeating it
  is a no-op.
- `RunSummary` gains `unseen: bool`, for the dot on the Questions list.

**Wording by viewer.** A customer sees one fixed sentence for `rejected` and
`expired`, "We couldn't verify an answer to this question.", on the run page and
in the notice, and the word "Couldn't verify" in lists. An admin sees the real
status in lists and on the run page: "Rejected" and "Expired" (new word:
"Expired"). `statusWords(status, role)` replaces the bare `STATUS_WORDS` table,
so the choice is in one place. The reviewer's note is in no customer response
(a test pins that). Showing it to admins, as an audit view of reviews, is out of
scope here: it needs the `reviews` row in the run detail and an admin-only field,
and fits stage 3 with the reviewer's own pages.

**Web.** A `NoticeBanner` in `App` for `customer` users: it fetches the unseen
list on mount and on `location.pathname` change, lists each outcome with a link
to the run, and a Dismiss that posts `seen` for each. `RunPage` posts `seen`
when it loads a run in one of the four statuses. Failures to fetch or mark are
silent: the banner is a convenience, and the Questions list is the source of
truth.

**Cleanup from stage 1.** `pending()` gets an explicit `ORDER BY created_at,
id` in SQL.

## Constraints

- No reviewer note, reply text or exception string in a customer response or
  log.
- Costs and usage are unchanged: expiry and seen write no usage rows.
- Migration 0007 is a new file; existing migrations stay as they are.
- A change that adds an architectural decision adds an ADR (`0014`).

## Left to the builder

The CHECK constraint's actual name; whether the banner is one component or two;
the interval default (60 s as now); the banner's markup and focus handling.

## Tests

Integration (local Postgres): the migration adds `expired` and `seen_at`;
`expire_unreviewed` expires only old `pending_review` runs and leaves answered,
failed, running and young held ones; the sweep and `resolve` racing on one run
leave one winner; `pending()` returns oldest first with equal timestamps broken
by id. Unit (fake store, API): `unseen=true` lists only the caller's four
statuses with null `seen_at`; `seen` marks and is idempotent; another user's
id is 404; an admin gets an empty list and a reviewer 403; the status words differ by role (customer: both "Couldn't verify"; admin: "Rejected", "Expired"); no customer response holds
the note; an expired run's detail releases no answer; a review of an expired
run is 409; `expire_loop` runs both sweeps and survives one failing. Web:
type-check and build; the banner shows on load and after navigation and
disappears after Dismiss, if the web package has a test pattern for it.
