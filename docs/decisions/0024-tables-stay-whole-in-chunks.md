# 0024: Tables stay whole in chunks

Status: Accepted
Date: 2026-12-16

## Context

Asked whom to notify before a six-hour well test with 2% H2S, the app answered
"within 0.5 km". Directive 060 says 3 km. The chunk it was given started inside the
table of section 2.3 and had only the last row, with no caption, headings or other
rows.

Chunks were cut at any paragraph, and each repeated up to 400 characters of the one
before. 13 of the 43 captioned tables in Directives 017 and 060 had a chunk starting
inside them. Three are too long for a chunk of 3,200 characters: tables 2 and 3 of
060 and 11.3 of 017.

## Decision

This amends the chunk rules of
[0020](0020-normalize-directive-text-at-ingest.md).

1. The parser finds each captioned table from what the page draws: a bold
   `Table <number>` with a line right under it, lines with the same left and right
   edge, and a page that starts with such a line for a table that continues. It
   marks where the caption, headings, rows and footnotes are, and changes no text.
2. A table that fits is in one chunk, whole. A longer one is split only where a new
   cell starts in its first column, and each part repeats the caption and headings.
3. The text a chunk repeats never comes from inside a table.
4. A table whose extent is unclear, or with a group of rows longer than a chunk, is
   chunked as before. Unclear means no line under the caption or the last row,
   ordinary text between the lines, or text set like a row right after the end. A
   first-column name beside the middle of its rows starts no group, so its rows stay
   with the name before it. Ingest logs a warning with its number and the reason. A test
   on the real PDFs pins the exact list, now empty. Tables 1, 2 and 3 of 060 may
   never be on it.

## Consequences

- The next ingest embeds both directives again, and chunk ids change. 060 goes from
  142 to 144 chunks and 017 from 468 to 469.
- A repeated caption can be quoted next to a row that it is not next to in the PDF.
  The words and their meaning are still the directive's.
- A new directive with a table that the parser reports as unclear fails CI once its
  PDF is in `data/raw/`. If it is ingested from elsewhere, there is only the warning.
- The rules come from two directives. A table drawn in a way nobody has seen could
  still be misread without a warning, so look at a new directive's tables by hand.
- In section 2.3 of 060, the rule to notify "24 to 72 hours before" temporary planned
  flaring is no longer in the same chunk as table 1, which has the distances. The
  first chunk used to hold both, so a question that needs both now needs two chunks.
  The chunk with the table still says "24 to 72 hours before", but about notifying
  again.
- Tables without a caption are still cut like any other text.
- A parser or chunking change can be measured before it is merged: ingest the branch
  into the homelab database from the workstation, then run `make eval`.
  [0021](0021-evals-run-from-a-working-tree.md) says that it cannot be. The app
  answers from the new chunks meanwhile, which is fine while the owner is its only
  user. Ingesting from `main` with `--force` undoes it.
- Revisit if a new directive draws its tables another way, such as with no lines.
