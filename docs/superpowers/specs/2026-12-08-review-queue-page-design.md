# Review queue page: design

Stage 3b of Grading + HITL. A reviewer opens the queue, reads a held draft
with the source behind each citation, and approves, edits or rejects it.
Stages 1 (hold and resume), 2 (expiry and notice) and 3a (stable citations)
are merged; release (a `v*` tag) follows this stage.

## Intent

Answers the judge is unsure about are held for a person (`PLAN.md`). The API
for it exists, but the reviewer's home is the placeholder "Nothing to review
yet", so no held answer can be released from the product. The reviewer must
be able to judge a draft from the page alone: what was asked, what was
drafted, why it was held, and what each citation says in its source.

## Evidence

Read from the code on `main`, 2026-12-08:

- `GET /api/reviews` returns every `pending_review` run, oldest first, in one
  response, each with its citations and the full `chunk_text` of every cited
  chunk (`copilot/routes/reviews.py`, `SqlRunStore.pending`). The payload grows
  with the queue; there is no limit.
- `POST /api/reviews/{run_id}` takes `{decision, edited_answer?, note?}`.
  Outcomes: 200 `{run_id, status}`, 404 unknown run, 409 not resumable or
  already resolved (including expired), 422 no valid citation or invalid body.
  Approve and edit are refused with 422 when no stored citation is `valid`.
- `_respond_review` (`copilot/graph.py`) releases the draft's citations that
  pass `citation_is_valid` against the checkpointed chunks; an edit replaces
  only `answer`. The reviewer cannot change which citations go out, and
  nothing re-grades an edited answer.
- The held draft is immutable after `_hold`; each citation carries `chunk_id`,
  `quote`, `valid`, `directive`, `edition`, `section`, `heading`, `chunk_text`.
- The web app: `Home` renders the placeholder for `reviewer`; `RunPage` is
  closed to reviewers; the header hides "Questions" from them. `AnswerCard`
  is the customer and admin view and must not gain reviewer-only content.
- The web package has no test runner; its gate is type-check, lint and build.

## Goals

- A reviewer's home is the queue: oldest first, a page at a time with
  "Load more" and the total shown.
- A reviewer opens one held run and sees the question, the draft answer, why
  it was held (the judge's confidence and its `supported`, `on_topic` and
  `checks_ok` flags), and each citation with its directive, section, edition,
  PDF link and lookup hint, its quote highlighted inside its chunk text, and
  whether the quote was checked valid.
- Approve, edit and reject, each with an optional internal note. An edit
  starts from the draft text and lets the reviewer untick citations (see
  Design); at least one valid citation must stay.
- Every error the decision can return is shown in words, and the queue
  refreshes so a resolved or expired item is gone.

## Non-goals and anti-goals

- The admin audit view of past reviews: the next PR after this one.
- Adding citations in an edit, re-grading an edited answer, search or
  filtering of the queue, assigning or locking items between reviewers,
  notifications.
- Anti-goal: any reviewer-only content (chunk text, the note, the grade
  detail) reaching a customer or admin response; the note and chunk text stay
  out of `AnswerCard` and every run response.
- Anti-goal: the page implying an edited answer was re-checked.

## Approaches

- **Queue size.** (a) Leave unbounded and document a cap: rejected, the
  payload carries chunk text per item. (b) **Chosen (owner):** a paged list
  with "Load more" and a total, light items in the list, chunk text only in
  the detail.
- **Editing and citations.** (a) Text only: leaves a rewritten answer beside
  citations that no longer fit. (b) **Chosen (owner):** the reviewer can drop
  citations; nothing can be added, so the invariant (every released quote is an
  exact substring of a retrieved chunk) cannot weaken. (c) Adding citations
  from any retrieved chunk: needs every retrieved chunk stored and a selection
  UI; a possible follow-up.
- **Where the detail lives.** (a) Expand in the list: simple, but no link a
  reviewer can share and the list stays heavy. (b) **Chosen (my call):** a
  detail route `/review/:id` and a list route `/review`.

## Design

- **List.** `GET /api/reviews` takes `limit` (default 20, capped) and a cursor
  that stays correct while items are resolved between pages (my call: a
  keyset on `(created_at, id)`, the order `SqlRunStore.pending` already uses,
  not on id alone), and returns the items, the pending count at the time of
  that request (the page shows the latest response's) and the next page's
  cursor, or none at the end. Reviewer role only, as today; admins stay
  refused. A list item has the run id, question, created time, the grade, and the
  citation count; it has no chunk text and no draft answer text beyond a short
  excerpt (builder's call). This changes the response shape from a bare list;
  the web app is its only consumer and has none yet.
- **Detail.** `GET /api/reviews/{run_id}` returns what `ReviewItemOut` carries
  today, plus each citation's `index` (its position in the held draft). 404
  for an unknown run, 409 when the run is not pending (resolved or expired).
  Reviewer role only. On a 409 the page shows "Already resolved or expired"
  and links back to the list.
- **Edit with `keep`.** The edit decision accepts `keep`, a list of citation
  indices. Absent, every valid citation is kept (today's behaviour). Present,
  it must be non-empty, contain no duplicates and only indices of valid
  citations of the held draft, or the request is refused with 422 and a fixed
  message before anything resumes (run stays `pending_review`). My call: the
  check lives in `Pipeline.review`, next to the `NoValidCitation` guard, as
  its own exception the route maps to 422, so the route never reads the draft
  and the rule lives once. `keep` on
  approve or reject is refused (the body validator, as for `edited_answer`).
  The released answer carries exactly the kept citations. Indices are stable
  because the held draft is immutable.
- **Page.** `/review` is the reviewer's home and has a header link. It lists
  items oldest first with question, age, confidence, and the total; "Load more"
  appends the next page. `/review/:id` shows the detail. Chunk text is shown
  as text, split around the first occurrence of the quote with the quote in a
  `mark`; never as markup. A citation with no valid quote is marked and cannot
  be kept. The edit box is pre-filled with the draft and carries the line "The
  edited text is not re-checked. Keep only citations that support it." After a
  successful decision the reviewer returns to the list, which reloads.
- **Errors in words.** 409: "Already resolved or expired", then the list
  reloads. 422 (no valid citation, or `keep` invalid): the fixed server
  message. Network or server failure: "Request failed", the form keeps its
  text.
- Routes: `PLAN.md` lists `/review`; it gains `/review/:id`. The reviewer's
  `Home` renders the queue; nothing else about roles changes.
- The generated `web/openapi.json` and `web/src/api/schema.d.ts` are
  regenerated with `make api-types`.

## Constraints

- No reviewer note, reply text or exception string in any customer response
  or log; the 409 and 422 messages stay fixed.
- Graph code never imports FastAPI; type hints and docstrings on every
  function; full-sentence test names; no plan references in code; the web gate
  is type-check, lint, build.
- A change that makes an architectural decision adds an ADR: this one adds one
  if the response-shape change and the drop-only edit are recorded as a
  decision (builder's call, one short record covering both).

## Left to the builder

Page size cap and cursor encoding; the excerpt of the draft in a list item;
the wording of the 422 for an invalid `keep`; component split and styling;
whether `keep` is carried in the resume payload as indices or resolved to
citation objects before resuming.

## Tests

Backend: paging (first page, next page after the cursor, total, an item
resolved between pages does not skip or repeat one, an empty queue); a list
item has no chunk text; the detail has chunk text and `index`; detail 404, 409
and reviewer-only; an edit with `keep` releases exactly those citations; `keep`
absent keeps all valid; empty, duplicate, out-of-range, and invalid-citation
`keep` are 422 and leave the run `pending_review` with no review row; `keep` on
approve and reject is refused; no customer or admin response contains chunk
text. Web: type-check, lint and build, and the page driven by hand against a
local app with the fake LLM and judge if one can be started, reporting what was
and was not checked.
