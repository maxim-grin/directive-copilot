# 0020: Normalize directive text at ingest

Status: Accepted
Date: 2026-12-10

## Context

Chunks kept the PDF's hard line wraps, so a correct quote that crosses a line
break failed the exact substring check and the judge never ran. Three of three
questions on the 0.6.0 deploy were held at confidence 0%, all six failing quotes
on a line break only.

Measured on `data/raw` with `parse_pdf` and `chunk_sections`, before and after
the change:

| | Directive 017 | Directive 060 |
| --- | --- | --- |
| chunks containing a newline | 449 of 467 before, 404 of 468 after | 141 of 142 before, 127 of 142 after |

The PDF's text boxes are single lines, so a wrapped sentence, a table cell and a
heading look alike in the text. Only line geometry tells them apart. Wrapping
the chunk text at query time, or telling the model to copy breaks, was rejected
(see the design spec, `docs/superpowers/specs/2026-12-09-ingest-text-normalization-design.md`).

## Decision

1. Text is normalized once, at ingest. `chunk_sections` receives paragraphs, not
   lines: `copilot/parse.py` joins consecutive lines of a section into one
   paragraph when `_wraps` holds (same page, next line below by about a line
   height, same size, no list marker, the first word would not have fitted on
   the line above).
2. `normalize` (in `copilot/parse.py`) collapses runs of whitespace to one
   space, strips the ends, and joins a line that ends in a hyphen to the next
   with no space, keeping the hyphen.
3. `citation_is_valid` stays an exact substring test. Grading, the judge and
   the prompt do not change.
4. Each document stores `normalizer_version` (migration 0008, default 0).
   `NORMALIZER_VERSION` in `copilot/parse.py` is bumped only when a rule changes
   the text produced. A document stored with an older version is re-ingested
   even when its sha256 matches. An older edition is still refused without
   `--force`.

## Consequences

- The first ingest after release re-chunks and re-embeds every stored
  document once (version 0 to 1). Chunk ids change. The embedder is local, so
  the cost is time, not tokens.
- Held runs that cite chunks by id depend on the stored chunk text, not the
  `chunks` table; any test that holds, re-ingests and approves must confirm it.
- A real line break inside a quoted span still fails the exact test. The
  break between two table cells is kept on purpose.
- A wrap the geometry misreads stays split and can still hold a quote. Narrow
  table columns and multi-column pages are the likely cases.
- Revisit if the geometry rules misjoin lists or tables on a new directive, or
  if quotes still fail on line breaks after the re-ask on the cluster.
