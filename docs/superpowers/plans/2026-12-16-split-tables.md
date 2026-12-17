# Keep Table Rows With Their Table Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A chunk with any row of a captioned table also has the table's caption, its column headings and the row's category.

**Architecture:** The parser finds tables from drawn lines and bold captions, and marks them on each `Section` as positions in its `boxes`. The chunker treats a table as one piece that is never cut or overlapped. A table that is too long becomes several pieces, each with the caption and headings. Ingest names every table it could not handle.

**Tech Stack:** Python 3.12, pdfminer.six, pytest. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-16-split-tables-design.md`

## Global Constraints

- **Do not start before PR #54 is measured and merged or dropped.** Then rebase this branch on `main`.
- **Stop and tell the owner if table 1, 2 or 3 of Directive 060 cannot be handled.** Never pin one of them as left, and never loosen a rule to hide it.
- `MAX_CHARS` (3,200), `OVERLAP_CHARS` (400), search, the prompt, the model and `citation_is_valid` do not change.
- No text is dropped or reordered. Headings that the PDF repeats after a page break stay where they are.
- A section without tables gives exactly the chunks it gives today.
- `data/raw/` is read-only. No network in tests. Agents never run `make eval`; the owner measures the branch before it merges (last section).
- `evals/cases.yaml` is frozen. **Stop and tell the owner if a section or phrase in it is no longer in any chunk.** Never edit the file.
- `NORMALIZER_VERSION` goes from 1 to 2, once, in Task 3.
- The pull request stays a draft until the owner has measured it.

## Review Focus

Inputs the spec implies that are most likely to bite. Each has a test below.

1. A paragraph right under a table, with no gap: it is not part of the table (Task 1).
2. A table whose first page ends right after its headings: the rows on the next page are part of it (Task 1).
3. A page that starts with a paragraph and has another table of the same width lower down: the earlier table does not continue there (Task 1).
4. Two tables one after the other, like 4.3 and 4.4 of Directive 017: two tables, each with its own caption (Task 1).
5. A one-line lead-in before a long table: it shares a chunk with the table's first part and does not become a tiny chunk (Task 2).

## The rules, as tried on both PDFs

Measured on all 43 tables. `grid line` means a drawn horizontal shape under 2 pt high whose row of segments has the same left and right edge as the table's first line, within 3 pt. Underlined links are drawn lines too, but they fail that test.

| What | Rule |
| --- | --- |
| Caption | A bold line matching `Table <number>`, with a drawn line at most 25 pt below its top. Its first line's segments give the edges and the first column |
| Column headings | The rows of text between grid lines, from the top, as long as every line in them is bold. None for table 11.3 |
| Continues on the next page | The first thing on that page inside the margins is a grid line |
| End | The last grid line on the last page, or before the next caption |
| Row group | Starts at a first-column line that is on a new page or more than 1.7 × its size below the previous first-column line. Repeats of the headings do not count |
| Footnotes | Arial lines of 8.5 pt or less directly under the end, on the same page |

Each table's first group starts right after its headings, whether or not its first column has text there (tables 6.2 and 12.2 of Directive 017, table 4 of Directive 060).

---

### Task 1: The parser marks tables

**Files:**
- Modify: `copilot/parse.py` (`Section`, `_read_lines`, `_texts`, `_sections`)
- Modify: `tests/pdf_fixture.py` (a bold font and drawn lines)
- Test: `tests/test_parse.py`

**Interfaces:**
- Produces, in `copilot/parse.py`:
  - `Table` (frozen dataclass): `number: str`, `start: int`, `headings: int`, `rows: tuple[int, ...]`, `notes: int`, `end: int`. All but `number` are positions in `Section.boxes`: the caption is `[start:headings]`, the column headings `[headings:rows[0]]`, each value in `rows` starts a row group, the footnotes are `[notes:end]`.
  - `Section.tables: tuple[Table, ...] = ()`
  - `Section.unread_tables: tuple[tuple[str, str], ...] = ()`: number and reason of each caption whose table is unclear. Its text stays in `boxes` as today.
  - Reasons, exact text: `no line under its caption`; `no line closes it`.
- Produces, in `tests/pdf_fixture.py`: `Text(font="Arial-Bold")`, drawn with base font `Arial-BoldMT`; `Rule(x0: float, x1: float, y: float)`, a filled shape 0.5 pt high with `y` from the page's top. `write_pdf` accepts both.

A bold `Table <number>` line inside another table, such as "Table 5 facility survey…" in the headings of table 7, is neither a table nor unread. `no line closes it` applies when nothing but headings lies above the last grid line of the last page.

- [ ] **Step 1: Extend the fixture.** Run `uv run pytest -q tests/test_parse.py tests/test_ingest.py`. Expected: all pass, as before.

- [ ] **Step 2: Write the failing tests** in `tests/test_parse.py`, on generated pages. Each asserts whole `Table` values, or texts cut out of `boxes` with them:

| Test | Page | Asserts |
| --- | --- | --- |
| `test_a_table_is_marked_with_its_parts` | Caption, headings, two row groups of two rows each, a footnote, a paragraph | One table; the six positions; the paragraph's box is at `end` |
| `test_a_table_takes_in_its_rows_on_the_next_page` | First page ends right after the headings; the next starts with a line, the headings again and the rows | One table over both pages; the repeated headings start no group |
| `test_a_table_ends_where_the_next_page_starts_with_text` | Next page: a paragraph, then a table of the same width | Two tables; the paragraph is in neither |
| `test_tables_one_after_the_other_stay_apart` | Two tables with only the second caption between them | Two tables; `first.end <= second.start` |
| `test_a_first_column_name_on_two_lines_starts_one_group` | A name wrapped onto a second line, 14 pt lower | One group |
| `test_a_table_without_bold_headings_has_none` | First row: bold name, plain text | `rows[0] == headings` |
| `test_text_that_only_names_a_table_is_not_one` | "Table 1 outlines…" in plain text; a plain "Table 54E" cell with a line under it | `tables == ()` and `unread_tables == ()` |
| `test_an_unclear_table_is_named_with_the_reason` | One bold caption without a line; one table with only its heading lines | `unread_tables == (("1", "no line under its caption"), ("2", "no line closes it"))`; every text still in `boxes` |

- [ ] **Step 3: Run them.** `uv run pytest -q tests/test_parse.py`. Expected: the eight fail, the rest pass.

- [ ] **Step 4: Implement** the rules in the table above. Read the drawn shapes in the loop that already goes over the pages in `_read_lines`, so each PDF is still laid out once. Marks must not change `boxes`.

- [ ] **Step 5: Run them.** Expected: all pass.

- [ ] **Step 6: Write the tests on the real PDFs** (`@pytest.mark.test_slow`, with the existing `venting` and `measurement` fixtures):
  - `test_real_tables_are_all_marked`: the numbers, in order, are `1` to `7` for 060. For 017: `2.1`–`2.2`, `4.1`–`4.5`, `5.1`–`5.6`, `6.1`–`6.3`, `7.1`, `8.1`–`8.3`, `11.1`–`11.3`, `12.1`–`12.4`, `14.1`–`14.9` (36).
  - `test_real_tables_end_where_they_should`: the last box before `notes` is as listed here, whole or as its ending: 060 table 1 `AER field centre`, table 2 `request`, table 3 `reduce the frequency of such incidents.`, table 7 `Triannually`; 017 table 8.3 `Initial`, table 11.3 `email address.`, table 14.5 `2004`.
  - `test_real_row_groups_start_at_the_first_column`: table 3 of 060 has 4 groups, starting `Partial equipment outage`, `Planned`, `Emergency†† or plant upset`, `Repeat nonroutine`; table 2 has 7, the first starting `Gas`; table 11.3 of 017 has 22, the first starting `How and When to Submit`.

- [ ] **Step 7: Run** `make test-slow`. Expected: pass. If table 1, 2 or 3 of 060 fails, **stop and tell the owner**.

- [ ] **Step 8: Prove `boxes` did not change.** Before and after this task, hash `(section, heading, boxes)` of every section of both PDFs. Expected: the same hash.

- [ ] **Step 9:** `make lint test`, then commit: `feat: mark tables when parsing a directive`.

---

### Task 2: The chunker keeps tables together

**Files:**
- Modify: `copilot/chunks.py`
- Test: `tests/test_chunks.py`

**Interfaces:**
- Consumes: `Table`, `Section.tables`, `Section.unread_tables` from Task 1.
- Produces: `chunk_sections(sections: Iterable[Section]) -> list[Chunk]`, unchanged signature; `tables_left(sections: Iterable[Section]) -> list[str]`, one line per table left as it is, in order, exactly `table <number> in section <section>: <reason>`. It holds every unread table, and each long table with a row group that does not fit in `MAX_CHARS` together with the caption and headings, with the reason `a group of rows is longer than a chunk`.

How a section is cut:

1. Its text becomes pieces. A table that fits in `MAX_CHARS` is one solid piece, with its footnotes if they fit too; otherwise they are ordinary text after it.
2. A longer table becomes several solid pieces. Each is the caption, the headings and as many whole row groups as fit in `MAX_CHARS - OVERLAP_CHARS`, always at least one. The footnotes join the last piece if the result fits in `MAX_CHARS`. The 400 spare characters leave room for a lead-in or an overlap.
3. Cutting works as today, with two limits. A cut never falls inside a solid piece: it moves to where the piece starts, or to its end if the piece opens the chunk. An overlap never starts inside one: it starts after it. If the overlap and the next solid piece do not fit in one chunk together, the chunk starts at the piece.

- [ ] **Step 1: Write the failing tests** on hand-made sections with `Table` marks:

| Test | Asserts |
| --- | --- |
| `test_a_table_that_fits_is_never_cut` | Text of 2,500 characters, then a table of 1,500: one chunk holds the whole table; no other chunk holds any of its cells |
| `test_the_text_after_a_table_does_not_repeat_its_rows` | Table, then 4,000 characters of text: the second chunk starts after the table |
| `test_each_part_of_a_long_table_has_its_caption_and_headings` | Five groups of 1,000: every chunk with a cell starts with the caption and headings; each group is whole, in one chunk only |
| `test_a_long_table_without_headings_repeats_its_caption` | As above, with `rows[0] == headings` |
| `test_footnotes_stay_with_a_table_when_they_fit` | Fitting: same chunk as the last row. Too long: still all stored, after the table |
| `test_a_lead_in_shares_a_chunk_with_the_table_it_introduces` | One line of 100 characters, then a long table: the line and the first part are in one chunk |
| `test_a_table_with_an_oversized_group_is_left_and_named` | `tables_left` gives the exact line; the chunks equal those of the same section without marks |
| `test_an_unread_table_is_named` | `["table 2 in section 1: no line closes it"]` |

- [ ] **Step 2: Run them.** `uv run pytest -q tests/test_chunks.py`. Expected: the new ones fail. The old ones pass, and must never need an edit: they prove that text without tables is cut as before.

- [ ] **Step 3: Implement**, then run again. Expected: all pass, every chunk within `MAX_CHARS`.

- [ ] **Step 4: Write the tests on the real PDFs** in `tests/test_parse.py` (`test_slow`, same fixtures):
  - `test_real_tables_left_as_they_are`: `tables_left` is `[]` for 060 and `[]` for 017. A comment says what to do when it fails: look at the table and fix the rules, or pin the new line with the owner's agreement; tables 1, 2 and 3 of 060 may never be pinned.
  - `test_real_notification_table_is_never_split`: in section 2.3 of 060, each chunk with `0.5 km radius` also has `Table 1.`, `within 1.5 km radius` and `within 3 km radius`, and there is exactly one such chunk.
  - `test_real_long_tables_repeat_what_gives_rows_meaning`: for tables 2 and 3 of 060 and 11.3 of 017, each row group is whole in exactly one chunk, after the caption and any headings.
  - `test_real_field_names_stay_with_their_instructions`: for each of the 22 groups of table 11.3, its first and last box are in the same chunk. The last is `Contact` with `email address.`
  - `test_real_chunks_keep_every_box`: every box of every section is in some chunk, whole or over consecutive chunks, in order.

  - `test_real_chunks_hold_every_expected_section`: `check_targets` from `copilot/evals/preflight.py` raises nothing for the cases of `load_cases(CASES)` and a `Corpus` built from `chunk_sections` of both directives. `CASES` is the one in `copilot/evals/__main__.py`. `Corpus.documents` may be empty: `check_targets` reads only `sections`. This is the evals' own check, so the test must not match phrases itself.

- [ ] **Step 5: Run** `make test-slow`. Expected: pass. The same stop rule as in Task 1 applies. If `test_real_chunks_hold_every_expected_section` fails, **stop and tell the owner** which case, section and phrase: the cases are frozen.

- [ ] **Step 6: Compare with `main`.** For both PDFs: sections without tables give the same chunks; report the chunk count and the number of chunks under 200 characters, before and after. If there are more short ones, name them and say why in the pull request.

- [ ] **Step 7:** `make lint test`, then commit: `feat: keep table rows with their table`.

---

### Task 3: Ingest, version and decision record

**Files:**
- Modify: `copilot/ingest.py` (`_ingest_file`), `copilot/parse.py` (`NORMALIZER_VERSION`)
- Create: `docs/decisions/NNNN-tables-stay-whole-in-chunks.md`, with the next free number; modify `docs/decisions/README.md`
- Modify: `README.md`, only if it describes how chunks are cut
- Test: `tests/test_ingest_integration.py`

**Interfaces:**
- Consumes: `tables_left(sections) -> list[str]` from Task 2.
- Produces: one `WARNING` per table left, exactly `directive <number>: <line> (left as it was)`.

- [ ] **Step 1: Write the failing tests:**
  - `test_ingest_warns_about_each_table_it_leaves`: a generated PDF with one unclear table. One warning with that exact text; the file is still ingested.
  - `test_a_document_stored_before_tables_were_kept_whole_is_ingested_again`: stored with `normalizer_version` 1 and the same file, ingest returns `ingested`, not `unchanged`.

- [ ] **Step 2: Run them** with `make test-integration` on a Postgres container named after the branch. Expected: both fail.

- [ ] **Step 3: Implement.** Log the warnings after the edition check, so a refused file logs none. Set `NORMALIZER_VERSION = 2`.

- [ ] **Step 4: Run** `make lint test test-integration test-slow`. Expected: all pass.

- [ ] **Step 5: Write the ADR** from `docs/decisions/template.md`. Context: the 0.5 km answer, 13 of 43 tables. Decision: the rules above, the pinned list, and that a repeated caption can be quoted next to a row it is not next to in the PDF. Consequences: both directives are embedded again at the next ingest; chunk ids change; a new directive with a table the rules cannot read fails CI once its PDF is in `data/raw`, and only logs a warning if it is ingested from elsewhere. Also say that a parser or chunking change can be measured before it is deployed: ingest the branch into the homelab database, run `make eval`, and undo it by ingesting from `main` with `--force`. 0021 says it cannot be; do not edit 0021, link the new record from its row in the index. In the README of decisions, mark 0020's chunk rules as amended by it.

- [ ] **Step 6:** Commit: `feat: warn about tables ingest leaves as they were`.

- [ ] **Step 7: Review.** One fresh reviewer for the whole branch, asked to try their own tables and page breaks. Fix the findings. Remove the container and scratch files. Update the pull request, leave it a draft, and ask the owner to measure it.

---

## Before the merge: the owner measures it

Run from the laptop. **This replaces the chunks in the homelab database**, so the app answers from them until the undo below. That is fine because the owner is the only user. `make eval` costs about $0.06.

This is the one exception to the README's rule against running ingest with the live database. Run only the commands below in terminal C: `make test-integration` there would create and drop databases on the live server.

| Terminal | Used for |
| --- | --- |
| **A, gateway** | Port-forward of LiteLLM, on port 4000 |
| **B, database** | Port-forward of Postgres, on port 5432 |
| **C, homelab database** | Everything else. It writes to the live database |

**1. Terminals A and B: forward both,** and leave them running.

```bash
kubectl -n directive-copilot port-forward svc/litellm 4000:4000     # terminal A
kubectl -n directive-copilot port-forward svc/postgres 5432:5432    # terminal B
```

**2. Terminal C: check out the branch and set the connections.** The database URL has the form shown under "Evals" in the README.

```bash
git fetch && git switch feat/split-tables && git pull
git status --short        # expected: nothing, or the run counts as uncommitted
export LLM_BASE_URL=http://127.0.0.1:4000
read -rs DATABASE_URL && export DATABASE_URL  # paste the database URL, then Enter
read -rs LLM_API_KEY && export LLM_API_KEY    # paste the gateway key, then Enter
```

**3. Terminal C: ingest both PDFs** through the gateway's `embed` alias, with the homelab's settings. The branch has no new migration, so do not run one.

```bash
ingest() {
  LLM_PROVIDER=openai_compatible EMBED_MODEL=embed \
    EMBED_MODEL_NAME=nomic-embed-text:v1.5 EMBED_DIM=768 \
    EMBED_DOC_PREFIX='search_document: ' EMBED_QUERY_PREFIX='search_query: ' \
    uv run python -m copilot.ingest "$@"
}
ingest
```

Expected: `directive 017 ingested` with 469 chunks, `directive 060 ingested` with 144, and no warning ending in `(left as it was)`. If it fails part way, run it again before going on: each directive is replaced by itself, so one can be new and the other old.

**4. Terminal C: run the evals** against the second baseline run.

```bash
make eval AGAINST=evals/results/baseline-2.json
```

Expected: warnings that the stored chunks of 017 and 060 differ, with `normalizer_version` 1 before and 2 after. No other model or setting may differ.

**5. Terminal C: read the answers the score cannot judge.** The judge passed `flare-warn-neighbours` when it gave only 0.5 km, and `pumpjack-noise-complaint` can fail with a right answer.

```bash
AFTER=evals/results/<new file>.json
jq -r '.attempts[] | select(.slug | IN("notify-well-test-sour", "flare-warn-neighbours", "pumpjack-noise-complaint"))
  | "\(.slug) \(.outcome): \(.answer)\n"' $AFTER
```

A search hit for `flare-warn-neighbours` no longer shows that the distances were found: its phrase is now in the chunk without table 1.

**6. Judge it** by the rules of [ADR 0023](../../decisions/0023-when-an-eval-result-justifies-a-change.md) with the limits of [ADR 0025](../../decisions/0025-eval-limits-after-bm25.md).

- [ ] No answer to `notify-well-test-sour` says 0.5 km.
- [ ] No answer to `flare-warn-neighbours` gives 0.5 km as the only distance.
- [ ] **Search:** any change from 33 of 63 is real. Every case that lost a hit is named and explained, even if the total went up.
- [ ] **Answers passed** are not worse: 18 of 63 or more.
- [ ] **Refusals:** `pumpjack-noise-complaint` fails only if it points to Directive 038 and gives no noise limit. The other 21 attempts are refused, or each failure is explained.
- [ ] **Off-topic** is 9 of 9.
- [ ] Something got better: search hits are above 33, or answers passed are 34 or more.

If one fails, do not merge. Put the result in the pull request and decide there.

**To undo it,** in terminal C. `--force` is needed: without it, ingest on `main` takes the newer chunks as up to date and skips both files.

```bash
git switch main && git pull
ingest --force
```

Expected: both directives `ingested`, with 468 and 142 chunks.

**7. Close all three terminals** when done.

## Only then: merge and release

1. Add the result to the pull request, mark it ready and merge it.
2. Release, and deploy with the homelab version bump.
3. No second ingest is needed if the measured chunks are still stored: the cluster's ingest Job would log both directives as `unchanged`. If they were undone, run "Ingest the directives" in the homelab's `docs/runbooks/checks.md` after the deploy. If the parser or chunker changed after the measurement, measure again, with `ingest --force` in step 3: the stored version is already 2.
