# 0016: A released answer carries a valid, linked citation

Status: Accepted
Date: 2026-12-07

## Context

Every citation quote is checked in code against a retrieved chunk. Chunk ids
are not stable: a re-ingest of a directive edition replaces the chunks. A
released answer already copies directive, edition and section into the run for
that reason, but a held draft kept only a chunk id and a quote, so a reviewer
could not see where it came from. Nothing linked to the source, and approving
a draft whose citations all failed the check released an answer with no
sources.

## Decision

- A citation is identified by directive, section and edition, never by chunk
  id. A held draft stores these and the chunk text when it is held, so a
  reviewer reads the source as it was and a re-ingest cannot change it.
- The link to the AER PDF is derived from the directive number by one
  function (`copilot.parse.source_url`) that ingest also uses. It is not
  stored per run. Every role sees the same link and a hint naming the section
  to search for; only reviewers receive the chunk text.
- Approve and edit are refused (422) when the stored draft has no valid
  citation; reject stays possible. Refusals are not answers and are unchanged.

## Consequences

- The link depends on AER keeping its URL pattern. Ingest and the link change
  together if it moves; a stored link would instead go stale per run.
- Held drafts stored before this change have no source fields and show none; a
  draft stored without a `valid` flag can only be rejected.
- Chunks carry no page number, so the hint names a section, not a page.
- A held draft with no valid citation can only be rejected or left to expire.
