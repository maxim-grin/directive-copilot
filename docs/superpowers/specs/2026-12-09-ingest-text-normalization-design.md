# Ingest text normalization: design

Normalize each directive section's text once, at ingest, so the chunks hold
running text instead of the PDF's hard line wraps. The citation check stays an
exact substring test and does not change.

## Intent

A customer asked three questions on the deployed 0.6.0 and all three were held
for review with confidence 0% and "Checks ok: no". The judge never ran. Every
quote the model returned was correct word for word, but the chunk text keeps
the PDF's line breaks, the model returns each quote as one line, and the
substring test fails on `\n` against a space. A correct, cautious answer then
needs a human and, with no valid citation, the reviewer can only reject it.
Fix the text where it is made, once, not on every request.

## Evidence

Measured on the two PDFs in `data/raw` with `parse_pdf` and `chunk_sections`
on `main`, 2026-12-09:

| | Directive 017 | Directive 060 |
| --- | --- | --- |
| chunks | 467 | 142 |
| chunks containing a newline | 449 | 141 |
| newlines in chunk text | 14,448 | 2,997 |
| lines starting a list item (`1)`, `a)`, `i)`, `-`) (approximate) | 1,024 | 720 |
| hyphen at a line end followed by a lowercase letter | 24 | 7 |
| runs of two or more ASCII spaces | 0 | 0 |

Held run quotes, all six failing on a line break only (read against the chunk
text the reviewer page showed; the test fixtures will check it in code):

- Directive 060 §6.3: `…a regulatory response` / `if another exceedance…`
- Directive 060 §7.12.5: `…may be subject to a` / `regulatory response.`
- Directive 017 §4.3.3.1 (two quotes): `…relating to` / `AER-required…` and
  `…at the` / `location where…`
- Directive 017 §7.5.4.2: `…for gas` / `wells and the oil battery…`

The one answer that passed quoted table cells that sat on single lines.

The parser's text boxes: 13,751 in Directive 017 and 2,969 in Directive 060.
Half are short (6,842 under 40 characters: cells, headings, last lines of
paragraphs). pdfminer puts most wrapped lines in separate boxes, but 1,689 boxes
in 017 (235 in 060) hold more than one line. So wrapped sentences, table cells
and headings look alike in the text; only the line geometry tells them apart.
On `main`, `_Line` carries `page`, `top`, `x0`, `font`, `size` and `text`, but no
right edge.

`chunk_sections` joins a section's PDF text boxes with `\n` and cuts at
`MAX_CHARS` (3200) (`copilot/chunks.py`). `_ingest_file` skips a file whose
sha256 matches a stored document that still has chunks, unless `force`
(`copilot/ingest.py`); a re-ingest of the same or a newer edition replaces the
chunks, an older edition is refused without `force`.

## Goals

- A quote that is a correct reading of a passage, including across a PDF line
  wrap, passes `citation_is_valid` unchanged.
- The six quotes above pass against their real chunk text.
- The stored chunk text is readable running text, so the model, the reviewer
  and the customer see the same text.

## Non-goals and anti-goals

- No change to `citation_is_valid`, the judge, or the "exact substring"
  invariant in `CLAUDE.md`.
- No fuzzy matching at grading time.
- No change to the embedding model or its dimensions.
- Anti-goal: a rule that joins text so aggressively that numbered lists,
  formulas and table rows become unreadable.
- Anti-goal: a re-ingest that leaves the cluster with half old, half new
  chunks for a directive.

## Approaches

- **(1) Whitespace-insensitive comparison at grading time.** Small, but the
  released quote is then not a substring of its chunk, which weakens the
  invariant; rejected.
- **(2) Same, then release the chunk's own span.** Keeps the invariant, but
  maps positions back through the collapsed text on every request; rejected as
  more machinery per request than one fix at ingest.
- **(3) Tell the model to copy line breaks.** Unreliable, and it cannot reach
  the hyphen case; rejected.
- **(4) Normalize at ingest.** **Chosen by the owner.** One pass when the text
  is made; grading, the prompt and the web stay as they are. Cost: a re-ingest
  that replaces every chunk id and re-embeds all 609 chunks on the local
  Ollama embedder.

## Design

- **Geometry decides what is a wrap.** The owner chose PDF geometry over a
  text-only rule so table rows and headings stay separate. In `parse.py`, give
  `_Line` a right edge (`x1`) and, per page, join consecutive lines of one
  section into one paragraph string when all hold: the next line is on the same
  page and starts below the previous one by about a line height (not in the same
  row, which is a table cell), its `x0` equals the previous line's `x0` (or is
  the hanging indent of a list item), the size matches, it does not start with a
  list marker, and its first word would not have fitted on the previous line
  (previous `x1` plus a space and that word passes the largest `x1` on the
  page). Measured 2026-12-10: the text is ragged-right (the line before
  `AER-required` ends 60 pt short of the margin), so "reaches the right edge"
  fails a held quote; the 7.12.5 quote wraps from a roman line to one that
  starts in italics, so the font cannot be compared. The thresholds are the
  builder's, set by testing on both PDFs.
  Section `boxes` then hold paragraphs, cells and headings; `chunk_sections`
  still joins them with `\n`, which now means a real break.
- A pure function `normalize(text: str) -> str`, applied to each joined
  paragraph: collapse runs of spaces, tabs and no-break spaces to one space,
  strip the ends, and join a line-end hyphen after a letter with the next
  lowercase letter with no space **keeping the hyphen** (`six-\nmonth` becomes
  `six-month`; my call: line-end hyphens in these directives are real compounds
  far more often than typesetter word breaks). A numbered or lettered list item
  starts its own paragraph because its marker sits left of the hanging indent.
- It is idempotent: `normalize(normalize(x)) == normalize(x)`.
- **Triggering the re-ingest.** The sha256 shortcut would skip every unchanged
  file. Documents record the normalizer's version (a new integer column,
  migration 0008, default 0 for stored rows); `_ingest_file` treats a document
  whose version is older than the code's as changed and re-chunks and
  re-embeds it, in one transaction per directive. After that a second run
  reports "unchanged".
- Chunk ids change on the re-ingest. A held run keeps its draft, grade and
  the chunk state in its checkpoint, and `_with_sources` copies each cited
  chunk's text and source into the released answer (a comment in `graph.py`
  says a re-ingest gives chunks new ids). Resuming a held run therefore reads
  the stored chunks, not the `chunks` table. The builder confirms this with a
  test that holds a run, re-ingests, then approves it; if that test fails the
  fix belongs in this change, not a later one.
- **Order of checks.** The sha256 shortcut still decides "unchanged", but a
  document whose normalizer version is older goes through the normal path,
  including `_check_edition`, so an older edition on disk is still refused
  without `force`.
- **The version constant** lives beside `normalize` and is bumped only when a
  rule changes the text it produces. A bump re-embeds everything (609 chunks on
  the local embedder); that is intended and cheap.
- **Retrieval quality.** No eval set exists yet (`evals/` is empty), so there is
  nothing to re-baseline. Embeddings do change with the text. Before and after
  the re-ingest, record the top five chunks (directive and section) for the
  four questions asked on 2026-12-09 and report any that moved.
- An ADR (0020) records the choice: normalize at ingest, keep the grading
  invariant. `PLAN.md` ingestion text is updated.
- **Owner step after release:** run the ingest job on the cluster, then ask
  the three questions again.

## Known limits

- A real break inside a quoted span still fails the exact test. The model kept
  the break between two table cells in the 72-hour answer, so real breaks look
  safe, but the re-ask after release is the proof.
- A wrapped line that the geometry misreads stays split and can hold a quote.
  Tables with narrow columns and multi-column pages are the likely places; the
  tests cover both PDFs' tables and list items.

## Constraints

- Ingest code does not import FastAPI; type hints and docstrings; full-sentence
  test names; no plan references in code.
- A migration is immutable once merged (`.claude/hooks/protect-files.sh`).
- `data/raw/` is read-only.

## Left to the builder

The geometry thresholds and column detection; whether `normalize` lives in
`parse.py`, `chunks.py` or its own module; the exact migration and column name; the log lines.

## Tests

Unit: each rule on a small string and on built `_Line` rows (a wrap joins, a same-row cell does not, a heading does not, a hanging-indent list item does); idempotence on both real PDFs' section text;
the six real quotes pass `citation_is_valid` against their real chunk text
(fixtures copied from the reviewer pages); a list `1)`..`3)` and a table
row stay on separate lines in the real PDFs' text. Integration (Postgres): ingest, then a bumped version
re-chunks and a second run is "unchanged"; chunk counts and max chunk length
stay within `MAX_CHARS`. Report the new chunk counts and the number of chunks
still containing a newline for both PDFs.

After release, by hand: re-ask the three held questions on the cluster and
report which are still held.
