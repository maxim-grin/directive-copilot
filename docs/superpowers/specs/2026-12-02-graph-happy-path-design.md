# Graph happy path: design

Milestone 3 of PLAN.md. A question typed on `/` returns a cited answer from
the ingested directives, and the run is saved with its token counts and cost.
No grading, review or evals yet.

## Intent

Prove the retrieval-to-answer path end to end on the real cluster before
stage 4 adds grading and human review on top. The graph built here is the one
stage 4 extends, so its shape (state, `thread_id`, node boundaries) is chosen
for that. "Cost per answer" in the milestone must be a stored number, not a
one-off print.

## Evidence so far

Measured (cluster, 2026-12-02, from the ingest results):

- 609 chunks stored under one embed model; ingest took 6 min; 4 of 5 raw
  searches hit. The miss: a noise question against 060 section 7.10, a
  187-character pointer chunk. Vector-only search missed it.
- LiteLLM idles at 917 MiB of the app's ~1.5 GB budget (one process).
- `chunks.tsv` already exists (generated, English config), so hybrid search
  needs no migration.

Not measured yet (first plan task measures them and records them in the plan):

- Whether `chat` and `chat-dev` honour `response_format: json_schema` through
  LiteLLM. A search result says Azure Luna rejects function tools together
  with reasoning, so tool calling is avoided.
- Tokens, latency and cost per answer on `chat`.
- App memory with langchain added, against the pre-change image.

## Goals

- `POST /api/ask` and the page on `/` return an answer, its citations and its
  cost for a question about the ingested directives.
- `answerable: false` is a first-class answer ("the context doesn't say").
- Every ask stores a `questions` row, a `runs` row and `llm_usage` rows.
- One retry on invalid structured output, then a stored `failed` run.
- A global cap of `ASKS_PER_HOUR` (default 60, my guess) asks: `/api/ask`
  counts `runs` created in the last hour, failed ones included, and returns
  429 with `Retry-After` past the cap.
- Switching `CHAT_MODEL` between `chat-dev` and `chat` is an env var only.

## Non-goals

Grading, the quote-is-substring check, the judge, confidence, `interrupt()`,
the review queue, evals, the `/costs` page, query-embedding usage (Ollama,
priced $0; added with stage 6), streaming, auth (separate change), per-client rate limiting.

## Anti-goals

- An answer shown as if verified. Citations are unchecked until stage 4, and
  the page says so.
- Prompt or cost shown for a failed run as if it answered.
- Any model call that bypasses a LiteLLM alias.

## Constraints

- Models only through LiteLLM aliases; no provider SDK or URL in app code.
- Graph code never imports FastAPI (ruff `TID251`).
- Costs stored when the row is written, at that moment's prices.
- Unit tests use a fake chat model and no network or DB; the hybrid SQL gets
  an `integration` test.
- `/api/ask` spends money. Accounts and roles are their own change (spec
  `2026-12-02-accounts-design.md`) and land first; this spec uses its
  `require_role` dependency and `users` table. It adds only a backstop:
  question length capped at 1000 characters and a global hourly cap on asks.
  Stage 8 sets a spend limit on the provider keys (OpenRouter, Foundry), the
  real ceiling if an account leaks.

## Approaches

- **A. LangGraph + `langchain-openai` (chosen, as PLAN says).** `ChatOpenAI`
  at the LiteLLM base URL with `with_structured_output`, and `UsageTracker` as
  a callback so every call is counted with no per-node code. Cost: a heavier
  dependency tree in an app already near its memory budget.
- **B. LangGraph with a thin urllib chat client next to the embedder.**
  Smaller, consistent with `llm.py`, but replaces PLAN's callback design with
  explicit usage plumbing. Rejected by the owner: they want both libraries.
- **C. Plain functions, no graph.** Stage 4's `interrupt()` needs LangGraph,
  so this is rework. Dropped.

If LiteLLM plus the app overrun memory, replacing the gateway (GoModel or
similar) is a separate decision, not part of this work.

## Design

**Graph.** `StateGraph` with `retrieve → answer → respond`, compiled once, no
checkpointer yet (stage 4 adds one). State: `question`, `chunks`, `draft`,
`run_id`. A `thread_id` (uuid) is stored on every run now so stage 4 can
resume without a migration.

**retrieve.** Embeds the question with the existing `Embedder` (query
prefix applied), then one SQL query fuses the vector rank and the full-text
rank by reciprocal rank fusion, top 6, filtered to the configured embed
model. Returns `[{chunk_id, directive, edition, section, text, score}]`. Lives
in `search.py` next to `nearest`.

**answer.** `ChatOpenAI(model=CHAT_MODEL)` with `with_structured_output`
using the JSON-schema method, into a Pydantic `Draft`:
`{answer, citations: [{chunk_id, quote}], answerable}`. The prompt says to
answer only from the numbered chunks and to set `answerable: false` when they
don't contain the answer. On a validation error, retry once with the error
text appended; a second failure sets the run to `failed`. The model is chosen
by a `get_chat_model(settings)` factory; `LLM_PROVIDER=fake` returns a fake
for tests.

**respond.** Writes `questions`, `runs` (status `answered` or `failed`,
`draft`, `final_answer` = draft, `thread_id`, `profile`) and `llm_usage`
rows (node `answer`, kind `chat`) in one transaction. Cost is computed here
from `config/prices.yaml` and stored. `UsageTracker` (a
`BaseCallbackHandler` reading `usage_metadata` in `on_llm_end`) is passed in
the graph's `config`, so retries are counted too.

**Data.** A migration (after the accounts one) adds `questions`, `runs` and
`llm_usage` as in PLAN's data model, plus `failed` as a run status and
`runs.user_id` (not null, references `users`: who asked). `llm_usage.run_id` is set;
`eval_run_id` stays null.

**Prices.** `config/prices.yaml` holds only the models in use now
(`chat`'s underlying model, `chat-dev` at $0), USD per 1M input/output
tokens. Stage 6 extends it (cached input, UI). A model missing from the file
stores `cost_usd` null and logs a warning rather than inventing a price.

**API.** `POST /api/ask {question}` (1 to 1000 characters) returns
`{run_id, status, answer, answerable, citations[], cost}`, where each citation
carries `quote`, `directive`, `edition`, `section`. `GET /api/runs/{id}`
returns the stored run. Both are sync `def` handlers (the graph blocks).
`failed` returns 502 with the run id. Over the hourly cap returns 429.
`/api/ask` needs role `customer`; admins and reviewers get 403.

`GET /api/runs` is the customer's question history: their own runs, newest
first (id, question, status, asked-at, cost). An admin gets everyone's
(read-only) and can filter by `user`; a reviewer gets 403.
`GET /api/runs/{id}` returns the run to its owner (a customer) or an admin,
and 404 to anyone else, so a customer can't tell which ids exist. (Stage 4
gives a reviewer access to runs pending review through the review routes.)

**Web.** `/` becomes the ask page: a textarea, a submit button, and an answer
card with citations, tokens and cost, labelled "citations not yet checked".
A "My questions" page at `/questions` lists past runs and opens one at
`/runs/:id`; for an admin it shows all runs with the asker. Regenerate `web/openapi.json` and `schema.d.ts`.

## Done means

- A customer sees only their own runs and gets 404 on another's; an admin
  sees all.
- `make test` green; the `integration` test for hybrid search green against
  Postgres.
- The same five questions as the ingest check, asked through the page on the
  cluster against `chat-dev`, then `chat`. Plan Results records: whether each
  retrieved the expected section, tokens, latency and cost per answer on
  `chat`, and app RSS before and after langchain.
- The noise question (060 section 7.10) retrieves its chunk with hybrid
  search, or the plan says why not.

## Left to the builder

- Prompt wording and how chunks are numbered in it.
- The RRF constant and exact SQL.
- Which key in `prices.yaml` matches the `model` LiteLLM reports for an alias;
  check it on a real response.
- Module layout (`graph.py`, `usage.py`) and the fake chat model's shape.
- Whether `with_structured_output` needs `include_raw` to expose usage; use
  whichever makes the callback see the tokens.
