# Keep table rows with their table: design

A chunk never holds part of a table without what gives it meaning: the caption,
the column headings and the row's category.

## Intent

A new hire asked whom to notify before a six-hour well test with 2% H2S. The app
answered 0.5 km. The right radius is 3 km. The answer was released, not held, so
nobody would have caught it.

The cause is in how section 2.3 of Directive 060 is stored. The chunk that search
returned starts inside table 1 and holds only its last row: 0.5 km, which is for
permanent batteries and plants. Nothing in that chunk says it is the last of five
rows.

## Evidence

Measured on `data/raw` with `parse_pdf` and `chunk_sections`, 2026-12-16.

**Section 2.3 becomes three chunks.** The first holds the whole of table 1, the
3 km row included. The second starts inside the table because each chunk repeats up
to 400 characters of the one before (`OVERLAP_CHARS`). So the table is not cut in
two: its last row is copied, without the caption, headings or other rows.

In the eval run, `notify-well-test-sour` and `notify-well-test-sweet` each got one
of the three, and neither got the chunk with its row.

| | Directive 017 | Directive 060 |
| --- | --- | --- |
| captioned tables | 36 | 7 |
| tables that a chunk starts inside of | 8 | 5 |

A table here means its rows on every page it covers, without footnotes. Table 12.4
of Directive 017 could not be measured.

**Three tables are longer than a chunk may be** (`MAX_CHARS`, 3,200), in
characters of stored text without footnotes:

| Table | Section | Length | Shape |
| --- | --- | --- | --- |
| 11.3 | 017 11.6 | about 5,010 | No column headings |
| 3 | 060 4.8 | about 3,960 | Categories such as "Planned" span several rows |
| 2 | 060 3.2 | about 3,860 | No lines between its rows |

**What the PDFs show about where tables are**, checked on every caption:

- A real caption is bold 9 pt text starting `Table <number>`, with a drawn line 10
  to 21 pt below it. `_read_lines` ignores drawn lines today.
- Text that only looks like a caption fails one of the two tests: "Table 1
  outlines scenarios…" has no line, and the cells "Table 54E" in table 14.5 of
  Directive 017 have a line but are not bold.
- No caption is repeated when a table runs onto the next page. The next page
  starts with a drawn line at the top, and all but table 11.3 repeat their column
  headings there. Those repeats already sit in the middle of the stored rows.
- A drawn line at the foot of a page does not prove that a table ended, and tables
  2 and 7 of Directive 060 have none there although their rows go on.
- The headings are not always between the first two lines. Tables 2.1, 6.2, 14.7
  and 14.8 of Directive 017 have more than one heading row, and table 8.3 has a
  double line.
- The first column names what follows. Each new cell in it starts a group of rows:
  "Planned" in table 3, "Gas" in table 2, "Sulphur In (t)" in table 11.3.

A throwaway trial of the rules below read all 43 tables. Each ended where the next
paragraph, caption or section begins, and the three long ones split cleanly. Their
largest group of rows is about 1,750 characters ("Planned" in table 3).

## Goals

1. A chunk with any row of a captioned table also has, before that row, the table's
   caption, its column headings, and the category the row belongs to.
2. A table that fits in one chunk is stored whole, in one chunk.
3. A longer table is split only where a new cell starts in its first column. So a
   category stays with all its rows, and in table 11.3 a field name always stays
   with its instruction.
4. The text repeated from the chunk before never comes from inside a table.
5. Footnotes directly under a table stay with it when they fit. They can change
   what a row means.

The category matters as much as the headings. In table 3 of Directive 060, "24
hours before" is for planned outages and "without delay" for emergencies, under
the same ">4 hours". Without the category, the 0.5 km mistake would happen again.

A table without column headings, such as table 11.3, repeats only its caption.

## Non-goals

- Tables without a caption, and figures.
- Turning tables into Markdown or any new layout. Cells keep the lines they have now.
- Fixing how columns are read, such as the Slave Lake and Edmonton phone numbers
  in 060 Appendix 2. That is separate parser work.
- Any change to search, the prompt, the model, `MAX_CHARS` or `OVERLAP_CHARS`.

## Anti-goals

- A wrong guess about where a table ends that drops, reorders or duplicates
  ordinary text. If the end of a table is unclear, or one group of rows is longer
  than a chunk, keep today's behaviour for that table and log a warning at ingest.
  Never guess silently.
- A table slipping onto that list unseen. A test on the real PDFs pins the exact
  list, so a new one fails CI. Tables 1, 2 and 3 of Directive 060 may never be on
  it: if one cannot be handled, the work stops and the owner decides.
- Tiny chunks, such as a caption alone or a few words left between two tables.

## Design

**Finding tables** belongs in `copilot/parse.py`, the only place that sees the
page. The evidence above gives the signs: font and line for a caption, a line at
the top of the next page for a continuation. Headings repeated after a page break
stay where they are, so no text is dropped.

**Splitting** belongs in `copilot/chunks.py`, which today sees only text. Sections
must therefore tell it which of their text is a table, its caption, headings and
categories, and where its rows start. Only the three long tables need rows; every
other table is kept whole. In a few of those the PDF reader joins cells into one
box (tables 6.2 and 8.3 of Directive 017, table 4 of Directive 060), so nothing may
depend on finding rows in a table that fits.

**The exact quote check does not change.** Repeated captions and headings are part
of the stored chunk, so a quote of a heading followed by a later row passes although
the two are not next to each other in the PDF. That is accepted: the words and their
meaning are the directive's.

**Re-ingest.** The stored text changes, so `NORMALIZER_VERSION` goes up by one, and
the next ingest rebuilds both directives. No migration. Held runs keep their sources
(ADR 0020).

## Left to the builder

How sections carry the table marks, and the tolerances in points. Table 2 of
Directive 060 has no lines between rows, so lines alone cannot find its groups.

## How we know it works

- A test for each goal, on generated PDFs or sections.
- On the real PDFs (`make test-slow`): all chunks of section 2.3 are checked. No
  chunk has "0.5 km radius" without "Table 1." and "3 km radius". Every part of the
  three long tables has its caption, headings where there are any, and category.
- On the real PDFs: no words are lost. Every box of every section is still in some
  chunk, in order.
- On the real PDFs: the list of tables left as they are equals the pinned one.
  The trial predicts that it is empty for both directives.
- On the real PDFs: every field name of table 11.3 is in the same chunk as the
  start and the end of its instruction.
- Every section and phrase in `evals/cases.yaml` is still found in the new chunks, by
  the evals' own check. The cases are frozen: if one goes missing, the work stops and
  the owner decides.
- Before merging, the owner ingests this branch into the homelab database and runs
  `make eval` against `evals/results/baseline-2.json`. The owner is the only user, and
  ingesting from `main` with `--force` undoes it. The comparison will say the corpus
  changed, which is expected. ADR 0023 decides, with the limits in ADR 0025.
  `notify-well-test-sour` must not answer 0.5 km, and `flare-warn-neighbours` must
  not give it as the only distance. The owner reads those answers, because the judge
  misses this.

This does not promise that both notification questions pass: search must still
return the chunk with the table. Keyword ranking is measured first for that reason.

## Order

After the two baseline files and the keyword ranking change. It gets its own plan
and pull request, and an ADR that amends the chunk rules of 0020.
