# 0017: Reviewers edit by dropping citations, never adding them

Status: Accepted
Date: 2026-12-08

## Context

An edit replaced only the answer text, and the draft's valid citations were
released as they were. Nothing re-grades an edited answer, so a rewrite could
sit beside citations that no longer fit it. The review page must also list
held runs, and `GET /api/reviews` returned every held run with its full chunk
text in one response.

## Decision

- An edit may carry `keep`: a list of citation indices of the held draft. When
  present it must be non-empty, free of duplicates, strict integers, and name
  only valid citations, else 422 and the run stays `pending_review`. When
  absent, every valid citation is kept.
- A reviewer can drop citations but never add one, so every released quote is
  still an exact substring of a retrieved chunk. The invariant "answers come
  only from retrieved chunks" is unchanged.
- `GET /api/reviews` is a keyset-paged list on `(created_at, id)` with
  `limit` (default 20, max 50) and an opaque `cursor`. It returns
  `{items, total, next_cursor}`, not a bare list. List items carry no chunk
  text. Chunk text is returned only by `GET /api/reviews/{run_id}`, reviewer
  only, and that call is 409 once the run is no longer `pending_review`.

## Consequences

- The edited prose is still not re-checked against the quotes, so the review
  page says so.
- Adding a citation would need every retrieved chunk stored with the draft and
  a selection UI. That is a possible follow-up, not part of this decision.
- The list response changed from a bare list. Its only consumer is the web
  app.
- The admin audit view is a later, separate change.
