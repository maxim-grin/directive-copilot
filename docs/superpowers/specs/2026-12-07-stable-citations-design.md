# Stable citations: design

Stage 3a of Grading + HITL. Every citation names a stable source (directive,
section, edition) with a link to the PDF, the same for customer, reviewer and
admin, and no answer is released without a valid one. Stage 3b is the review
queue page; release after both.

## Intent

A citation must point at something a person can look up and that does not
change under them. Today a released answer already copies directive, edition
and section into the run, but a held draft keeps only a chunk id and a quote,
so a reviewer cannot see where it came from, and nothing links to the source
or stops an answer going out with no valid citation. The owner asked that a
citation always be part of the answer, be a stable reference rather than a
chunk, be visible to every role, and link to the AER PDF with a hint of the
section to look up.

## Evidence

Read from the code on `main`, 2026-12-07:

- `_with_sources` (`copilot/graph.py`) copies directive, edition and section
  into a released answer, "a re-ingest gives chunks new ids"; all three are
  `None` for a chunk that was not retrieved.
- `_hold` stores the draft with `chunk_id`, `quote` and `valid` per citation.
  The chunk text and its source are only in the graph state (the checkpoint).
  `GET /api/reviews` returns `chunk_id`, `quote`, `valid`; no source.
- `_respond_review` keeps only citations that pass `citation_is_valid`, but an
  approve or edit with none left still releases an answer with no sources.
- `CitationOut` (`copilot/routes/runs.py`) has quote, directive, edition and
  section; no link. `AnswerCard.tsx` shows them as text.
- Directive numbers are stored as `"017"` and `"060"`. Ingest builds
  `documents.source_url` from `SOURCE_URL =
  https://static.aer.ca/prd/documents/directives/Directive{}.pdf`
  (`copilot/parse.py`). Both PDFs answer HTTP 200, `application/pdf`
  (checked 2026-12-07). Chunks store no page number.

## Goals

- A citation in every response that carries one shows directive, section and
  edition, a link to the AER PDF, and a lookup hint ("open the PDF and search
  for section 7.10"), identically for customer, reviewer and admin.
- A held draft stores each citation's source and the chunk text when it is
  held, so the reviewer can read the quote in context and nothing is looked up
  later.
- No answer is released with zero valid citations: approve and edit are
  refused (422) when the draft has none; reject stays possible.

## Non-goals and anti-goals

- The review queue page (stage 3b); the admin audit view of past reviews.
- Page numbers or deep links into the PDF (chunks have no page).
- Changing refusals ("couldn't find that"): they are not answers and carry no
  citations by design.
- Re-grading, or changing how citations are checked.
- Anti-goal: a link that is wrong or dead presented as authoritative.

## Approaches

- **Where the reviewer's source comes from.** (a) Join `chunks` at read time:
  breaks when a re-ingest deletes the chunk. (b) Read the LangGraph checkpoint:
  couples the API to graph state. (c) **Chosen:** store the source and chunk
  text in the held draft when it is held, the same pattern as
  `_with_sources` for released answers.
- **The link.** (a) Store `documents.source_url` per citation. (b)
  **Chosen (my call, not yet confirmed by the owner):** derive it from the
  directive number with one function that shares ingest's URL pattern. No
  schema change, and it works for runs already stored. The cost: if AER
  changes its URL pattern, ingest and the link change together, which is the
  intent.
- **The citation rule.** (a) Allow with a warning: rejected, the customer gets
  an answer with nothing behind it. (b) **Chosen:** refuse approve and edit.

## Design

- `copilot/parse.py` exposes `source_url(directive: str) -> str` built from
  `SOURCE_URL`; ingest calls it; the API calls it for the link.
- `_hold` stores, per citation, `directive`, `edition` (ISO date), `section`,
  `heading` and `chunk_text`, `None` where the chunk was not retrieved, next to
  the existing `valid`. Held drafts stored before this change lack the fields;
  every reader treats them as absent ("source not recorded").
- `CitationOut` and `ReviewCitationOut` gain `source_url: str | None`
  (derived; `None` with no directive). `ReviewCitationOut` also gains
  `directive`, `edition`, `section`, `heading`, `chunk_text`.
- `POST /api/reviews/{run_id}`: for `approve` and `edit`, if the stored draft
  has no citation with `valid` true, return 422 with a fixed message, before
  anything is resumed, so the run stays `pending_review`. `reject` is
  unaffected.
- `AnswerCard.tsx` shows every citation as: the quote, "Directive 060,
  section 7.10, edition 2022-03-01", a link "Open Directive 060 (PDF)" opening
  in a new tab with `rel="noopener noreferrer"`, and the hint "In the PDF,
  search for section 7.10". A citation with no source says "Source not among
  the retrieved text" and has no link. The stale line "citations not yet
  checked" is removed if the data now supports saying so.
- The API types are regenerated (`make api-types`).

## Constraints

- No reviewer note or exception text in a customer response; the chunk text is
  document text, shown to reviewers only until 3b decides otherwise (customers
  and admins see directive, section, edition, link and hint, not chunk text).
- Graph code never imports FastAPI; type hints and docstrings on every
  function; full-sentence test names; the web package has no test runner, so
  its gate is type-check, lint and build.
- A change that makes an architectural decision adds an ADR: this one adds
  none; it applies the existing rule that answers come only from retrieved
  chunks.

## Left to the builder

Exact response field names beyond those above; the hint's wording; the
message of the 422; whether the held-draft source fields are a nested object.

## Tests

Unit: `source_url("060")` and `("017")` give the two PDF URLs; a held run's
stored draft carries directive, section, edition and chunk text per citation
(fake store); `GET /api/reviews` returns them and `source_url`; approve and
edit on a draft with no valid citation are 422 and the run stays
`pending_review`, reject succeeds; a held draft stored without the new fields
still lists without error; a customer's run detail carries `source_url`, and
no chunk text; a refusal still releases no citations. Web: type-check, lint
and build; the card shown by hand against a local run if one can be started.
