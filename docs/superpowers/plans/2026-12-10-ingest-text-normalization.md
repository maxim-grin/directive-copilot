# Ingest Text Normalization Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Chunks hold running text, so a correct quote across a PDF line wrap passes the unchanged substring check.

**Architecture:** `parse.py` joins wrapped lines into paragraphs using line geometry, through one `normalize` function. `documents` records the normalizer version, and `ingest` re-chunks and re-embeds a document stored by an older one.

**Tech Stack:** pdfminer.six, SQLAlchemy text SQL, Alembic, pytest.

**Spec:** `docs/superpowers/specs/2026-12-09-ingest-text-normalization-design.md`

## Global Constraints

- `citation_is_valid`, the judge, the prompt, the web and the embedding model do not change. No fuzzy matching.
- Joined lines keep a line-end hyphen: `six-` + `month` is `six-month`.
- `NORMALIZER_VERSION = 1`; stored rows default to 0. Bump only when a rule changes the text produced.
- An older edition is still refused without `--force`; replacement stays one transaction per directive.
- Chunks stay at most `MAX_CHARS` (3200). `chunk_sections` does not change.
- Ingest code never imports FastAPI; type hints and docstrings on every function; full-sentence test names; no plan or task references in code.
- Migration is `0008` (immutable once merged). `data/raw/` is read-only.
- Tests that parse the real PDFs carry `@pytest.mark.test_slow` (`make test-slow`); Postgres tests are `integration` (`make test-integration` with `DATABASE_URL`).
- Commit subjects at most 50 characters; push after every commit.

## Review Focus

- A ragged-right line ending far from the margin because the next word is long (`AER-required`): joined.
- A wrapped line starting in italics or bold: joined.
- A list item that follows a full-width line at the same indent: stays separate.
- No-break spaces and double spaces inside a line: one space.
- A sentence that crosses a page break stays split; its quote is held for review, never released wrong.

---

### Task 1: Join wrapped lines into paragraphs

**Files:**
- Modify: `copilot/parse.py` (`_Line`, `_read_lines`, `_join`, `_texts`)
- Test: `tests/test_parse.py` (also give the `_Line(...)` built at line 207 the new fields)

**Interfaces:**
- Produces: `copilot.parse.normalize(text: str) -> str`: treats `\n` as a line wrap; collapses runs of whitespace (no-break space included) to one space, strips; a line ending in a hyphen attached to the character before it joins with no space, keeping the hyphen (as `_join` does today); a spaced dash and every other line end join with one space. Idempotent.
- Produces: `copilot.parse.NORMALIZER_VERSION: int = 1`, beside `normalize`.
- `_Line` gains `x1: float` (right edge) and `lead: float` (width of its first word, from the chars' boxes).

Measured on the real PDFs: body text is 11 pt with 17 pt line pitch, paragraph gaps 24 pt or more, page right edge about 541, list hanging indent 18.7 pt (marker at 117.4, continuation at 136.1).

A line continues the one before when all hold:
1. same page, and `0 < next.top - prev.top <= 1.7 * prev.size` (and more than `SAME_ROW`);
2. sizes within 0.5 pt (fonts are **not** compared);
3. `next` does not start with a list marker: `1)`, `a)`, `iv)`, `-`, `•`;
4. same `x0` within 2 pt, or `prev` starts with a marker and `next.x0` is up to 40 pt right of it;
5. `prev.x1 + space + next.lead > edge`, where `edge` is the largest `x1` among the page's lines (a space is about `0.25 * size`).

Apply this to neighbours in the existing row order of `_texts`: when the last line of one box and the first line of the next satisfy it, they become one string. Keep the existing within-box joining. `_join` goes through `normalize`.

- [x] **Step 1: Write failing unit tests**

Add `normalize` to the imports. In the generated PDFs every glyph is 500 wide, so at 11 pt a character is 5.5 pt.

```python
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("a  b\t c d", "a b c d"),
        ("  padded \n line  ", "padded line"),
        ("a six-\nmonth period", "a six-month period"),
        ("tap 1 -\nupstream", "tap 1 - upstream"),
        ("the AER-\nDirective", "the AER-Directive"),
    ],
)
def test_normalize_joins_wraps_and_collapses_spaces(raw: str, expected: str) -> None:
    assert normalize(raw) == expected
    assert normalize(expected) == expected


FULL = "x" * 70  # from x=99 this ends at 484, the page's right edge
```

Then one test per row below. Each builds `[*INTRO, *page]` with `build` and asserts `boxes(...)["1"]`. Rows use `Text(x, y, text)`.

| Test name | Lines (x, y, text) | Expected boxes |
| --- | --- | --- |
| `test_a_wrapped_line_joins_the_one_before` | (99,130,FULL), (99,147,"tail.") | `(FULL + " tail.",)` |
| `test_a_line_that_ends_short_for_a_long_next_word_joins` | (99,130,FULL), (99,147,"y"*60), (99,164,"z"*30) | one box (second line is 55 pt short, the 165 pt word did not fit) |
| `test_a_short_line_ends_its_paragraph` | (99,130,FULL), (99,147,"Short."), (99,164,"Next.") | `(FULL + " Short.", "Next.")` |
| `test_a_wider_gap_starts_a_new_paragraph` | (99,130,FULL), (99,156,"Next.") | `(FULL, "Next.")` |
| `test_a_list_item_does_not_join_the_line_before` | (99,130,FULL), (99,147,"2) second") | `(FULL, "2) second")` |
| `test_a_list_items_hanging_indent_joins_it` | (99,130,"1) "+FULL[:67]), (117,147,"tail.") | one box |
| `test_an_indented_line_after_plain_text_stays_apart` | (99,130,FULL), (117,147,"tail.") | two boxes |
| `test_cells_on_one_row_stay_apart` | (99,130,"Left cell"), (300,130,FULL[:30]) | two boxes |
| `test_a_different_size_stays_apart` | (99,130,FULL), `Text(99,147,"small",size=8)` | two boxes |
| `test_a_wrap_into_another_font_joins` | (99,130,FULL), `Text(99,147,"tail.","Arial")` | one box |
| `test_a_paragraph_stays_split_at_a_page_break` | page 1: (99,720,FULL); page 2: (99,70,"tail.") | `(FULL, "tail.")` |

- [x] **Step 2: Run** `uv run pytest tests/test_parse.py -q`. Expected: FAIL (`normalize` does not exist).
- [x] **Step 3: Implement** the fields, `normalize`, `NORMALIZER_VERSION` and the paragraph merge.
- [x] **Step 4: Run** `make test`. Expected: PASS, existing parse and chunk tests included.
- [x] **Step 5: Write the real-PDF tests** (`test_slow`)

```python
@pytest.mark.parametrize(
    ("fixture", "section", "quote"),
    [
        ("venting", "6.3",
         "the AER may issue a regulatory response if another exceedance of the 6-in-6 criterion"),
        ("venting", "7.12.5", "may be subject to a regulatory response."),
        ("measurement", "4.3.3.1",
         "including EFM relating to AER-required production data submitted to Petrinex"),
        ("measurement", "4.3.3.1",
         "flared, or vented as occurring at the location where the fuel use, flaring, or venting took place."),
        ("measurement", "7.5.4.2",
         "under the gas battery for gas wells and the oil battery for oil wells."),
    ],
)
@pytest.mark.test_slow
def test_real_quotes_across_line_wraps_are_valid(
    request: pytest.FixtureRequest, fixture: str, section: str, quote: str
) -> None:
    directive: Directive = request.getfixturevalue(fixture)
    chunks = [
        Passage(...)  # chunk_id=i, text=chunk.text, other fields any valid value
        for i, chunk in enumerate(chunk_sections(directive.sections))
        if chunk.section == section
    ]
    assert any(
        citation_is_valid(Citation(chunk_id=c.chunk_id, quote=quote), chunks)
        for c in chunks
    )
```

Build `Passage` from its definition (grep `class Passage`).

Also add `test_real_paragraphs_normalize_to_themselves`: for both fixtures, every box satisfies `normalize(box) == box`.

The list test `test_real_list_numbers_come_before_their_items` gets one more assertion: each of its 12 items starts a line (`item == items[0] or "\n" + item in text`). The existing `test_real_table_rows_stay_together` stays as is; add `assert "Bitumen As per" not in text` only if the two cells are separate boxes on `main` (check first).

- [x] **Step 6: Run** `make test-slow`. Expected: PASS. If a quote still fails, print the lines' `top/x0/x1/size` there and fix the rule, not the quote.
- [x] **Step 7: Count** chunks and chunks containing `\n` per PDF with `chunk_sections(parse_pdf(...).sections)`; before is 467/449 (017) and 142/141 (060). Put the after numbers in the PR description. Read 20 random multi-line chunks for glued list items or table rows.
- [x] **Step 8: Commit** `fix: join wrapped PDF lines into paragraphs`

### Task 2: Re-ingest documents from an older normalizer

**Files:**
- Create: `copilot/migrations/versions/0008_normalizer_version.py`
- Modify: `copilot/ingest.py` (`_ingest_file`)
- Test: `tests/test_ingest_integration.py`, `tests/test_reviews_integration.py`

**Interfaces:**
- Consumes: `NORMALIZER_VERSION` from `copilot.parse`.
- Produces: column `documents.normalizer_version integer NOT NULL DEFAULT 0` (revision `"0008"`, down `"0007"`, downgrade drops it).

- [x] **Step 1: Write failing tests**

```python
def test_a_document_from_an_older_normalizer_is_ingested_again_once(
    db: str, old: Path
) -> None:
    run(db, old)
    with get_engine(db).begin() as connection:
        connection.execute(text("UPDATE documents SET normalizer_version = 0"))
    assert run(db, old) == [Outcome("099", "ingested", 2)]
    assert query(db, "SELECT normalizer_version FROM documents") == [
        str(NORMALIZER_VERSION)
    ]
    assert run(db, old) == [Outcome("099", "unchanged", 2)]
```

(Match `query`/`rows` stringification used by the neighbouring tests.)

In `test_reviews_integration.py`: `test_a_held_run_is_approved_after_the_chunks_were_replaced`. Same setup as the rebuilt-app test, with `EMBED_DIM=8` set before `migrate`. Ingest `directive_pdf(...)` with `FakeEmbedder(8)` and model `"fake-embed"`, ask (held), ingest again with `force=True`, approve. Assert 200 `approved`, and `GET /api/runs/1` returns one citation whose `section` is `PASSAGE.section`.

- [x] **Step 2: Run** `make test-integration`. Expected: the first FAILS (no column). The held-run test is expected to PASS already; if it fails, fix it in this task.
- [x] **Step 3: Implement.** The unchanged shortcut also needs `d.normalizer_version >= NORMALIZER_VERSION`; the insert writes `NORMALIZER_VERSION`. Nothing else: the older document goes down the normal path, including `_check_edition`. Log nothing new unless the reason for a re-ingest is otherwise invisible; one `info` line naming it is enough.
- [x] **Step 4: Run** `make test test-integration`. Expected: PASS. Update any migration test that pins head to `0007`.
- [x] **Step 5: Commit** `feat: re-ingest text from an old normalizer`

### Task 3: Record the decision

**Files:**
- Create: `docs/decisions/0020-normalize-directive-text-at-ingest.md` (from `template.md`, Status Accepted)
- Modify: `docs/decisions/README.md` (row 0020), `PLAN.md` ("Ingestion" steps 2 and 4, and the `documents` line of the data model)

- [x] **Step 1: Write** the ADR: context is the spec's Evidence table and the held quotes; decision is join at ingest, keep the exact-substring check; consequences are re-embedding all chunks on a version bump, new chunk ids, and the spec's Known limits.
- [x] **Step 2: Update** `PLAN.md`: skip now also requires a current normalizer version; chunking runs on paragraphs.
- [x] **Step 3: Commit** `docs: record ingest text normalization`

## After release (owner, on the cluster)

1. Before the ingest job, for the four questions of 2026-12-09: `python -m copilot.search "<question>" --k 5`, save the output.
2. Run the ingest job. Expect both directives "ingested", then "unchanged" on a second run.
3. Search again; report which of the top five moved.
4. Re-ask the three held questions; report which are still held.
