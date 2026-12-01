# Ingest (milestone 2)

Date: 2026-11-30
Size: a project, spanning this repo and `maxim-grin/homelab`.

## Measured starting point

The database has the `vector` extension and no application tables. No eval
scores, token costs or rows exist.

| File in `data/raw/` | Directive | Released | Pages | Tokens (chars / 4) |
| --- | --- | --- | --- | --- |
| `Directive060.pdf` (sha256 `7eb972f7…`) | 060 | 2026-03-27 | 109 | ~63,000 |
| `Directive017.pdf` (sha256 `928d9a7e…`) | 017 | 2026-09-28 | 413 | ~215,000 |

Measured with `pdfminer.six` on those files, except the table results:

- **Headings.** Lines in an Arial font, at least 9.9 pt, starting at most
  105 pt from the left with a section number, found every numbered outline
  entry on its outline page ±1: 114 of 114 (060) and 294 of 294 (017), with no
  number twice. 017 yields 92 more, subsections its outline omits; the ones
  inspected are real. 060 yields none.
- **Outline alone is not enough.** 017's destinations often do not point at
  the heading (seen with PyMuPDF), and the outline omits those 92 subsections.
- **Heading layout.** The number and its title are often separate lines at the
  same height (93 headings in 060, 129 in 017). Headings come out in numeric
  order; on three table pages of 017 the library emits text above a heading
  after it, or the reverse.
- **Running header and footer** sit 35 pt from the top and 34 pt from the
  bottom. All pages are portrait letter except four landscape ones in 017.
- **Superscripts** flatten (`10³ m³` reads `103 m3`) and carry no flag.
  Taking characters under 0.8 of the line's usual size and raised more than
  1.5 pt finds 146 raised `3` in 060 and 1,035 in 017. PyMuPDF's own flag gave
  146 and 1,027; in 017 the size rule also finds more raised `1` and `2`
  (52 and 58), not yet inspected.
- **Tables** (tried with PyMuPDF). Its detector kept every cell in place on fully ruled test
  tables, 11 of 16 without gridlines. On 060 page 11 it returned 13 rows for
  6, invented a `ColN` header and cut a cell in two, so a quote of that cell
  matched the plain text and not the Markdown. It invented headers in 10 of 24
  tables (060) and 53 of 110 (017). Plain text drops empty cells.
- On 060 page 11, 3 of 3 whole-cell quotes survive in `pdfminer.six` text.
- Reading both files took about 31 s; peak memory was 58 MiB.
- Ollama's `nomic-embed-text:v1.5` sets `num_ctx` 8192 and has no template, so
  it adds no task prefix. The model expects `search_document: ` and
  `search_query: `.

Not measured: embedding speed on the cluster.

## Intent

Put the current editions into pgvector with the section and edition date each
piece came from, so that retrieval can later cite an exact clause. Run it the
way the cluster will keep running it, as a Job, and prove with a raw
similarity query that the right sections come back.

## Goals

- One command, run as a cluster Job, fills `documents` and `chunks` for 060
  and 017.
- A second run changes nothing. A new edition replaces the old one's chunks.
- A search command shows the nearest chunks for a question.
- A database restore procedure is written and tried, now that there is data.

## Non-goals

Hybrid or full-text search, the graph, chat or judge calls, `llm_usage` rows,
a vector or text index, Markdown tables, Directive 056, any API or UI change.

## Anti-goals

- A half-ingested directive visible to queries.
- Two embedding models in one table.
- A section lost without an error.
- Model calls triggered by a deploy.

## Constraints

- `CLAUDE.md` invariants: one embedding model per table; ingestion idempotent
  per file hash and model; models only through LiteLLM aliases; same image on
  both environments; no FastAPI import in ingestion.
- The migration works with the previous release's code.
- Namespace enforces the `restricted` pod security level; the root filesystem
  is read-only.
- Tests touch no network.

## Approaches

Starting the Job:

| Approach | Trade-off |
| --- | --- |
| **Suspended CronJob, Job created by hand** (picked) | Deploys never depend on Ollama or LiteLLM; one hand step after an empty-namespace sync |
| ArgoCD `PostSync` hook | No hand step; a gateway outage marks the sync failed |
| Plain Job in Git, renamed to rerun | Visible in Git; each rerun needs a PR |

Tables:

| Approach | Trade-off |
| --- | --- |
| **Plain text** (picked) | Quotes stay simple; column headers detach from values, so a table answer may be wrong |
| Markdown from table detection | Right on ruled tables; breaks rows and quotes on the AER page tested, and takes more code |

Not tested: whether a model answers better from either. Revisit if table eval
cases fail.

PDF library:

| Approach | Trade-off |
| --- | --- |
| **`pdfminer.six`** (picked) | MIT, like this repo; no superscript flag, slower |
| `pymupdf`, as `PLAN.md` said | Fast, flags superscripts, detects tables; AGPL-3.0 or commercial |
| `pdfplumber` | MIT, adds table detection and packages nothing here uses; its default text mode mixes table columns |

Finding sections (builder's side of the work, decided here):

| Approach | Trade-off |
| --- | --- |
| Regex on text, as `PLAN.md` suggests | Also matches contents lines and numbers inside tables |
| PDF outline | Misses 92 subsections of 017; positions unreliable |
| **Heading font and margin, checked against the outline** (picked) | Found everything in both files; tied to AER's current template, and the check fails loudly if that changes |

## Design

### Parsing

| Part | Rule |
| --- | --- |
| Document fields | Directive number and title from the PDF's title; `edition_date` from "Release date:" on page 1; `source_url` is `https://static.aer.ca/prd/documents/directives/Directive<number>.pdf`; `sha256` of the file |
| Body | Headings are looked for from the outline page of section 1, and text from that heading to the end is kept. Cover, contents and 060's "Abbreviations" are left out |
| Margins | Lines within 50 pt of the top or bottom are dropped |
| Order | Text belongs to the nearest heading above it by page and height. Within a section, boxes run by page, then row (tops within 3 pt of the row's first), then left edge; lines inside a box the same way. The library's own order reads down table columns, swaps values between them and varies between runs |
| Headings | As measured above. Appendices: an Arial line "Appendix N", at least 10.9 pt, gives section `Appendix N`. A title on its own line beside the number (whatever its size), or wrapped (same size), is joined |
| Check | Every numbered or appendix outline entry must be found, and no section id repeats; otherwise the file fails, naming them. "Blank Page" entries are ignored |
| Empty sections | A heading with no text of its own makes no chunk |
| Text | Lines of one text box are joined with a space (none after a trailing hyphen); boxes are separated by a newline |
| List numbers | 017 draws 218 list numbers, `1)` to `12)`, as images (58 pages, 20 bitmaps). An image 6–16 pt wide and 9.5–12 pt high is identified by the SHA-256 of its decoded soft mask (of its pixels if it has none), and its number is written before the line that starts at most 20 pt to its right on the same row (`1) text`). Such an image with a line beside it but an unknown digest, or a known number with no line beside it, fails the file, naming the page. Other images are ignored. 060 has none |
| Superscripts | A raised small run (rule above) that is a number, optionally with a minus, decimals, comma-separated parts or a trailing comma, is written `^n` (`10^3 m^3`, `^0.5`). Footnote numbers get the same mark; symbols are left alone. The extra raised `1` and `2` in 017 are inspected, and the rule tightened if they are not superscripts |

A file without a release date, an outline or any section fails.

### Chunks

- Never across sections. A section of at most 3,200 characters (about 800
  tokens) is one chunk; a longer one splits at box, then sentence, then word
  boundaries, with about 400 characters of overlap.
- Expect several hundred chunks.
- `text` holds body only. The embedded string is the document prefix, then
  `Directive <number>, section <section> <heading>`, a newline and the text.

### Data (migration `0002`)

```
documents (id, directive unique, title, edition_date, source_url, sha256)
chunks    (id, document_id → documents on delete cascade, section, heading,
           text, tsv generated from heading and text, embedding vector(EMBED_DIM),
           embed_model)
```

All columns are required. The migration reads `EMBED_DIM`, default 768.

### Embedding (`copilot/llm.py`)

`openai_compatible` calls the LiteLLM `embed` alias; `fake` returns
deterministic vectors of `EMBED_DIM` for tests. Requests go one batch at a
time. A reply with the wrong count or dimension is an error. A query waits 30 s
on a silent gateway; an ingest batch waits 600 s.

| Variable | Default | Homelab |
| --- | --- | --- |
| `LLM_PROVIDER` | `openai_compatible` | same |
| `LLM_BASE_URL`, `LLM_API_KEY` | none | LiteLLM service and master key |
| `EMBED_MODEL` | `embed` | same |
| `EMBED_MODEL_NAME` | none, required | `nomic-embed-text:v1.5` |
| `EMBED_DIM` | 768 | 768 |
| `EMBED_DOC_PREFIX` | empty | `search_document: ` |
| `EMBED_QUERY_PREFIX` | empty | `search_query: ` |

`EMBED_MODEL_NAME` is what `chunks.embed_model` stores: the alias stays `embed`
when the model behind it changes, and LiteLLM's reply names only the alias. The
prefixes end in a space, which manifests must quote.

### `python -m copilot.ingest [--force] [paths…]`

With no paths, every PDF in the packaged `data/raw/`.

1. Refuse, before any work, if `chunks` holds another `embed_model`.
2. Per file: skip as unchanged if the stored hash matches and chunks are stored.
3. Refuse an edition older than the stored one.
4. Parse and embed everything, then in one transaction take an advisory lock,
   repeat the model and edition refusals (two Jobs can overlap), delete the
   directive's old rows and insert the new ones.
5. Log directive, edition, section and chunk counts, and duration.

`--force` re-ingests an unchanged file and accepts an older edition: it is how a
parser or prefix change reaches stored chunks. It never mixes models. Any
failure exits non-zero and leaves that directive as it was; directives already
done stay.

### `python -m copilot.search "<question>" [--k 5]`

Embeds the question with the query prefix, orders chunks by cosine distance and
prints rank, distance, directive, edition, section, heading and the start of the
text. Exits non-zero if there are no chunks. The query lives in a function that
retrieval can reuse.

### Image and docs

- `pdfminer.six` becomes a runtime dependency; the image gains `data/raw/`.
- `make check-image` also runs ingest and search with the fake provider.
- `README.md`: running ingest, and AER named as the source of the PDFs.
- `PLAN.md`: ingestion and config sections match this design, `pdfminer.six`
  replacing `pymupdf`.
- `REFERENCES.md`: 017's edition is September 2026, not December 2024.
- ADR: ingest is started by hand.
- Version 0.2.0.

### `homelab`

- CronJob `ingest`, `suspend: true`, same image, args
  `python -m copilot.ingest`, restricted security context, the variables above
  with the LiteLLM key from its Secret, a deadline and a memory limit. Run with
  `kubectl -n directive-copilot create job --from=cronjob/ingest <name>`.
- The app Deployment gets the same variables, so
  `kubectl exec deploy/app -- python -m copilot.search "…"` works.
- The migration Job gets `EMBED_DIM`.
- Runbook: running ingest, and restoring a dump. The restore is tried by loading
  the newest dump into a scratch database from a one-off pod that mounts the
  backup volume, comparing row counts, and dropping it. Replacing the live
  database is written down and left untried.

### Release order (owner)

1. Merge the app PR; tag `v0.2.0`.
2. Merge the `homelab` PR.
3. Create the ingest Job; run the searches.
4. Run a backup by hand; try the restore.

## Testing

- Unit, on small generated PDFs: headings, margins, superscripts, chunk limits,
  the outline check, bad files.
- Unit, on the real PDFs: both release dates; sections 060 `2.3`, `3.2`, `7.10`,
  `Appendix 1` and 017 `7.4.1.1`, `10.5.2` exist; no running header in any
  chunk; no chunk over the limit.
- Integration, fake embeddings: first run, unchanged rerun, replaced edition,
  refused older edition, refused second model, a failure that leaves old rows.

## Done when

- The Job completes on the cluster. `documents` has two rows dated 2026-03-27
  and 2026-09-28; every chunk has the same `embed_model`; a second Job reports
  both unchanged.
- At least 4 of these 5 searches show an expected section in the top 5, with all
  results recorded:

  | Question | Expected |
  | --- | --- |
  | Who must be notified before flaring, and how much notice is needed? | 060 `2.3` |
  | How long may a gas well test flare before a permit is needed? | 060 `3.2`, `3.3.1` |
  | What noise requirements apply to flaring? | 060 `7.10` |
  | How is a truck's liquid volume measured with a weigh scale? | 017 `10.5.2` |
  | What is the maximum uncertainty of monthly volume for gas systems? | 017 `1.3`, `1.7.2`, `1.8.2` |

- The Job's duration and the chunk counts are recorded.
- The restored scratch database has the live row counts.

## Risks

- Table answers may be wrong (see Approaches). If tables need converting,
  `pdfplumber` adds detection on the same library. A table whose column is one
  text box is stored column by column (017 Table 6.2).
- Text inside images is not extracted: formulas (017 section `7.4.1.1`),
  060's permit decision tree (section `3.3`) and other figures. List numbers
  are the exception; a new edition that draws them at another size would lose
  them without an error.
- 060 Appendix 1 has two columns, and a wrapped term is split around its
  definition.
- Embedding speed and Ollama's memory use under a few hundred chunks are
  unknown; its limit is 2 GiB. The Job deadline starts generous.
- How ArgoCD reports a suspended CronJob has not been tried here.
- Chunk ids change on re-ingest, so anything stored later that cites a chunk
  must keep its own copy of the quote and section.

## Left to the builder

Module layout, database access style, HTTP client (no provider SDK), batch
size, log wording, Job resources and deadline.
