# 0014: Held runs nobody reviews expire after a TTL

Status: Accepted
Date: 2026-12-07

## Context

A run held for review (0013) waits until a reviewer resolves it. A customer
whose run is never reviewed waits forever. Nothing is measured yet: how long
reviewers take needs real use. The app already runs a cleaner loop every 60 s
that fails stale `running` runs.

Rejected: a Kubernetes CronJob. It runs without a web replica, but adds a
manifest and a second place for the same rule. Rejected: telling the customer
by push or polling. The owner chose a notice on the next page load.

## Decision

- A `pending_review` run older than `REVIEW_TTL_HOURS` (default 72), counted
  from `created_at`, becomes `expired`, with `resolved_at` set.
- The existing cleaner loop does it, with `RunStore.expire_unreviewed`.
- It is store-only: it never touches the graph or its checkpoints. A
  checkpoint left at `review` is harmless, because a review of a run that is
  not `pending_review` is refused (409).
- The sweep and a reviewer share the guard `WHERE status = 'pending_review'`,
  so exactly one of them wins a run.

## Consequences

- A customer sees `expired` as "couldn't verify", never as an answer.
- Expired runs keep their checkpoints; nothing prunes them yet.
- Expiry needs a running web replica, as the stale-run sweep does.
- Revisit the 72 hours once real review times are measured.
