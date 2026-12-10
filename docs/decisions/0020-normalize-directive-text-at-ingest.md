# 0020: Normalize directive text at ingest

Status: Accepted
Date: 2026-12-10

## Context

Chunks kept the PDF's hard line wraps, so a correct quote that crosses a line
break failed the exact substring check and the judge never ran. Three questions
on the 0.6.0 deploy were held at confidence 0%, all six failing quotes on a line
break only.

Measured on `data/raw` with `parse_pdf` and `chunk_sections`, before and after
the change:

| | Directive 017 | Directive 060 |
| --- | --- | --- |
| chunks containing a newline | 449 of 467 before, 404 of 468 after | 141 of 142 before, 127 of 142 after |

pdfminer puts most wrapped lines in separate text boxes, so a wrapped sentence,
a table cell and a heading look alike in the box text. Only line geometry tells
them apart. Three alternatives were rejected (see the design spec,
`docs/superpowers/specs/2026-12-09-ingest-text-normalization-design.md`): a
whitespace-insensitive comparison at grading time, the same plus releasing the
chunk's own span, and telling the model to copy line breaks.

## Decision

1. Text is normalized once, at ingest. `chunk_sections` receives paragraphs, not
   lines. `copilot/parse.py` tests each line against the line above with
   `_wraps`: same page, about one line below, same size, left edge within 2 pt
   (or up to 40 pt right of a list-marker line), no list marker, and the first
   word would not have fitted on the line above. A line that passes joins that
   paragraph, whether or not it is in the same box.
2. `normalize` (in `copilot/parse.py`) collapses runs of whitespace to one
   space and strips the ends. A line that ends in a hyphen not preceded by a
   space joins the next with no space, keeping the hyphen; a spaced dash keeps
   its space.
3. `citation_is_valid` stays an exact substring test. Grading, the judge and
   the prompt do not change.
4. Each document stores `normalizer_version` (migration 0008, default 0).
   `NORMALIZER_VERSION` in `copilot/parse.py` is bumped only when a rule changes
   the text produced. A document stored with an older version is re-ingested
   even when its sha256 matches. An older edition is still refused without
   `--force`.

## Consequences

- The first ingest after release re-chunks and re-embeds every stored document
  once (version 0 to 1). Chunk ids change. On the homelab the embedder is local,
  so the cost is time; on Azure the embedding model is paid, so the cost is
  tokens too.
- A held run keeps each citation's source in its stored draft and checkpoint, so
  it can still be approved after a re-ingest gives chunks new ids
  (`test_a_held_run_is_approved_after_the_chunks_were_replaced`).
- A real line break inside a quoted span still fails the exact test. The break
  between two table cells in separate boxes is kept on purpose.
- A wrap the geometry misreads stays split and can still hold a quote. Narrow
  table columns and multi-column pages are the likely cases.
- Revisit if the geometry rules misjoin lists or tables on a new directive, or
  if quotes still fail on line breaks after the re-ask on the cluster.
