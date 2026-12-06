# Graph Happy Path Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A customer asks on `/` and gets a cited answer from the ingested directives, saved with tokens and cost.

**Architecture:** A `retrieve → answer → respond` LangGraph in `copilot/graph.py`, wrapped by a `Pipeline` that inserts the run before the graph and marks it failed on any error. Storage is a `RunStore` protocol (SQL and in-memory fake), like `UserStore`. Routes in `copilot/routes/runs.py`; a lifespan task expires stuck runs.

**Tech Stack:** `langgraph` (1.2.x), `langchain-openai` (1.8.x), `pyyaml`, existing FastAPI, SQLAlchemy, Postgres + pgvector, React.

**Spec:** `docs/superpowers/specs/2026-12-02-graph-happy-path-design.md`

## Global Constraints

- Models only through LiteLLM aliases; no provider SDK or URL in app code. Graph, store and usage modules never import FastAPI.
- Question: 1 to 1000 characters. Cap: `ASKS_PER_HOUR`, default 60, counts every run of the last hour; past it 429 with `Retry-After`.
- Run statuses added now: `running`, `answered`, `failed` (the table's CHECK also allows `pending_review`, `approved`, `edited`, `rejected`).
- Chat call: timeout 60 s, `max_retries=0`. One retry on invalid output with the error text appended.
- Cleaner: runs `running` for more than 10 minutes after `created_at` become `failed`; once at startup, then every 60 s.
- `/api/ask`: role `customer`. `/api/runs`, `/api/runs/{id}`: `customer` (own only; another's id is 404) and `admin` (all, `?user=<username>`); `reviewer` 403.
- `failed` answers 502 with the run id, gateway errors included.
- Costs computed and stored when the usage row is written. Unknown model: `cost_usd` null plus a warning, never 0.
- The answer is shown labelled `citations not yet checked`.
- Unit tests: fakes, no DB, no network. Never run `make eval`. Integration tests only against a local Postgres.
- New migration is `0004`; committed migrations are immutable.

## Verified library behaviour

Probed 2026-12-05 against a local fake endpoint (`langchain-openai` 1.8.7, `langchain-core` 1.9.1, `langgraph` 1.2.25):

- **Do not pass the Pydantic class to `with_structured_output`.** With a class, invalid output raises `pydantic.ValidationError` from inside the SDK even with `include_raw=True`, `on_llm_end` never fires, and the tokens are lost. Pass a dict schema and validate in the node:

  ```python
  schema = convert_to_openai_function(Draft, strict=True)  # langchain_core.utils.function_calling
  structured = model.with_structured_output(schema, method="json_schema", include_raw=True, strict=True)
  result = structured.invoke(messages)  # {"raw": AIMessage, "parsed": dict | None, "parsing_error": Exception | None}
  ```

  Non-JSON and empty replies give `parsed=None` with `OutputParserException`. A reply with missing keys gives a `parsed` dict and no error, so `Draft.model_validate` is required.
- A `BaseCallbackHandler` passed as `graph.invoke(state, config={"callbacks": [tracker]})` receives `on_llm_end` for calls made inside a sync node, including calls whose output fails to parse.
- Tokens: `generation.message.usage_metadata["input_tokens" / "output_tokens"]`. Model: `generation.message.response_metadata["model_name"]`.
- `ChatOpenAI(model=..., base_url=f"{LLM_BASE_URL}/v1", api_key=..., timeout=60, max_retries=0)` sends exactly one request; HTTP 429 and 500 raise.
- A `BaseChatModel` subclass that implements `_llm_type` and `_generate`, and overrides `with_structured_output` to return `self | RunnableLambda(parse)` yielding the same three keys, drives the same node and callback.

## Review Focus

- Blank (whitespace only) question, or one holding a NUL character: 422, no run stored, nothing spent. (Task 6)
- No passage retrieved (empty `chunks`, or wrong `EMBED_MODEL_NAME`): run `failed`, chat model never called. (Task 5)
- Citation naming a chunk that was not retrieved: kept with its quote and a null source, never given another chunk's source. (Task 5)
- Chat or embedding settings missing: 503 before a run is inserted, so no cap slot is burned. (Task 6)
- Model missing from `prices.yaml`: cost shows as unknown everywhere, never `$0`. (Tasks 4, 6, 7)

## Decisions this plan adds to the spec

- `draft` stores the model's output as is. `final_answer` is the draft with `directive`, `edition` and `section` copied into each citation, so a re-ingest (new chunk ids) cannot blank old answers.
- A run's total cost is null if any of its usage rows has a null cost.
- `CHAT_MODEL` defaults to `chat-dev`; `PROFILE` defaults to `local`.

---

### Task 1: Spike the gateway, record prices and baseline

Needs the cluster. The owner runs it or approves each command; the `chat` calls cost a fraction of a cent. No product code.

**Files:**
- Modify: this plan's Results section
- Create: nothing in the repo; the script goes to a temporary directory

- [x] **Step 1: Run the probe in the app pod** — it has `LLM_BASE_URL` and `LLM_API_KEY` and needs only the standard library:

  ```python
  # spike.py: kubectl --kubeconfig "$PROD_KC" -n directive-copilot exec -i deploy/app -- python - < spike.py
  import json, os, time, urllib.error, urllib.request

  obj = lambda p: {"type": "object", "properties": p, "required": list(p), "additionalProperties": False}
  citation = obj({"chunk_id": {"type": "integer"}, "quote": {"type": "string"}})
  schema = obj({"answer": {"type": "string"}, "citations": {"type": "array", "items": citation},
                "answerable": {"type": "boolean"}})
  prompt = "Answer only from the numbered chunks.\n[chunk 7] Operators must notify the AER 24 hours before planned flaring.\n\nQuestion: How much notice is needed before planned flaring?"
  for model, times in (("chat-dev", 5), ("chat", 3)):
      for _ in range(times):
          body = {"model": model, "messages": [{"role": "user", "content": prompt}],
                  "response_format": {"type": "json_schema", "json_schema": {"name": "Draft", "strict": True, "schema": schema}}}
          request = urllib.request.Request(os.environ["LLM_BASE_URL"].rstrip("/") + "/v1/chat/completions",
              data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
          request.add_unredirected_header("Authorization", "Bearer " + os.environ["LLM_API_KEY"])
          start = time.perf_counter()
          try:
              reply = json.load(urllib.request.urlopen(request, timeout=60))
              content = reply["choices"][0]["message"]["content"]
              try:
                  valid = set(json.loads(content)) == {"answer", "citations", "answerable"}
              except (TypeError, ValueError):
                  valid = False
              print(model, "valid" if valid else "INVALID", reply.get("model"), reply.get("usage"), f"{time.perf_counter() - start:.1f}s")
          except urllib.error.HTTPError as error:
              print(model, "HTTP", error.code, error.read().decode(errors="replace")[:300])
          except OSError as error:
              print(model, "error", error)
  ```

- [x] **Step 2: Gate** — `chat` must answer `valid` 3 of 3. If it rejects `response_format` or returns invalid output, stop and ask the owner. `chat-dev` may fail some: record the rate and carry on.
- [x] **Step 3: Get prices** — USD per 1M input and output tokens for `openai/gpt-6-luna` from `https://openrouter.ai/api/v1/models` (public, no key; per-token values times 1,000,000). Record them with the date, and the exact `model` strings the probe printed.
- [x] **Step 4: Memory baseline** — with release 0.3.0 running, log in a few times, then `kubectl --kubeconfig "$PROD_KC" -n directive-copilot exec deploy/app -- cat /sys/fs/cgroup/memory.current`. Record bytes.
- [x] **Step 5: Record in Results, commit and push** — `git commit -m "docs: record gateway probe results"`.

### Task 2: Run tables and run store

**Files:**
- Create: `copilot/migrations/versions/0004_runs.py`, `copilot/runs.py`, `tests/fake_runs.py`, `tests/test_runs_integration.py`
- Modify: `tests/test_migrate_integration.py` (head revision, if asserted)

**Interfaces — Produces** (`copilot/runs.py`):

```python
Status = Literal["running", "answered", "failed", "pending_review", "approved", "edited", "rejected"]
STALE_AFTER = timedelta(minutes=10)

@dataclass(frozen=True)
class UsageRow:
    node: str; kind: str; provider: str; model: str
    input_tokens: int; output_tokens: int; cost_usd: Decimal | None

@dataclass(frozen=True)
class Run:
    id: int; user_id: int; username: str; question: str; status: Status
    draft: dict[str, Any] | None; final_answer: dict[str, Any] | None
    created_at: datetime; usage: tuple[UsageRow, ...]
    @property
    def cost_usd(self) -> Decimal | None: ...   # None if no rows or any row is None

class RateLimited(Exception):
    retry_after: int                            # whole seconds, at least 1

class RunStore(Protocol):
    def start(self, user_id: int, question: str, thread_id: UUID, profile: str, per_hour: int) -> int: ...
    def finish(self, run_id: int, status: Status, draft: dict[str, Any] | None,
               final_answer: dict[str, Any] | None, usage: Sequence[UsageRow]) -> None: ...
    def get(self, run_id: int) -> Run | None: ...
    def newest(self, user_id: int | None = None, username: str | None = None) -> list[Run]: ...
    def expire_stale(self) -> int: ...          # rows changed

class SqlRunStore:                              # SqlRunStore(database_url)
```

`FakeRunStore` in `tests/fake_runs.py` implements the same protocol in memory, takes `FakeUserStore` for usernames, and has a settable `now`.

Schema (`0004`, `down_revision = "0003"`): `questions(id, text NOT NULL, created_at)`; `runs(id, question_id NOT NULL REFERENCES questions, user_id NOT NULL REFERENCES users, thread_id uuid NOT NULL, status text NOT NULL CHECK (...), draft jsonb, grade jsonb, final_answer jsonb, judge text, profile text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), resolved_at timestamptz)`; `llm_usage(id, run_id bigint REFERENCES runs, eval_run_id bigint, node text NOT NULL, kind text NOT NULL CHECK (kind IN ('chat','embedding','judge')), provider text NOT NULL, model text NOT NULL, input_tokens integer NOT NULL, output_tokens integer NOT NULL, cost_usd numeric(10,6), created_at)`. Ids are identity columns as in `0003`. Indexes: `runs (created_at)`, `runs (user_id, created_at)`, `llm_usage (run_id)`.

`start` is one transaction (`get_engine(url).begin()`):

```sql
SELECT pg_advisory_xact_lock(hashtext('copilot.asks'));
SELECT CEIL(EXTRACT(EPOCH FROM created_at + interval '1 hour' - now()))
  FROM runs WHERE created_at > now() - interval '1 hour'
  ORDER BY created_at DESC OFFSET :per_hour - 1 LIMIT 1;  -- a row means the cap is reached
-- then insert the questions row and the runs row
```

- [x] **Step 1: Write failing integration tests** in `tests/test_runs_integration.py` (fixture: `database`, `migrate`, one user via `SqlUserStore`):
  - `test_a_started_run_is_stored_as_running_with_its_question_and_asker`
  - `test_finish_stores_status_answer_and_usage_rows`: `get(id).usage` equals what was passed; `cost_usd` is their `Decimal` sum, and `None` when one row's cost is `None`
  - `test_the_cap_counts_failed_and_running_runs_and_reports_retry_after`: `per_hour=2`, third `start` raises `RateLimited` with `0 < retry_after <= 3600`; no third `questions` row
  - `test_runs_older_than_an_hour_do_not_count` (backdate with `UPDATE runs SET created_at = now() - interval '61 minutes'`)
  - `test_parallel_starts_cannot_pass_the_cap_together`: 10 threads, `per_hour=3`, exactly 3 succeed
  - `test_expire_stale_fails_only_old_running_runs`: backdate by 11 minutes; an 11-minute `running` run becomes `failed`; a 9-minute `running` and an old `answered` run stay; returns 1
  - `test_newest_filters_by_user_id_and_username_and_orders_newest_first`; an unknown username gives `[]`
- [x] **Step 2: Run** `make test-integration` (local Postgres). Expected: FAIL, no module `copilot.runs`.
- [x] **Step 3: Write the migration, `copilot/runs.py` and `FakeRunStore`.**
- [x] **Step 4: Run** `make test-integration && make test && make lint`. Expected: PASS.
- [x] **Step 5: Commit and push** — `git commit -m "feat: store questions, runs and llm usage"`.

### Task 3: Hybrid search

**Files:**
- Modify: `copilot/search.py`, `tests/test_search_integration.py`

**Interfaces — Produces:**

```python
@dataclass(frozen=True)
class Passage:
    chunk_id: int; directive: str; edition_date: date; section: str; heading: str; text: str; score: float

def hybrid(database_url: str, question: str, vector: Sequence[float], model_name: str, k: int = 6) -> list[Passage]
```

Reciprocal rank fusion, constant 60, top 20 from each side, both filtered to `embed_model = :model`, ordered by score descending then chunk id. The full-text query must OR the words: `plainto_tsquery` and `websearch_to_tsquery` AND them, so a whole question matches almost no chunk.

```sql
q AS (SELECT replace(plainto_tsquery('english', :question)::text, '&', '|')::tsquery AS query)
-- keyword side: WHERE c.tsv @@ q.query ORDER BY ts_rank_cd(c.tsv, q.query) DESC, c.id LIMIT 20
```

- [x] **Step 1: Write failing integration tests:**
  - `test_hybrid_ranks_a_chunk_found_by_both_sides_first`
  - `test_a_keyword_only_match_is_returned_though_its_vector_is_far`: more than 20 chunks closer by vector, the target shares only one word with a many-word question
  - `test_hybrid_ignores_chunks_of_another_embed_model`
  - `test_a_question_of_only_stopwords_still_returns_vector_matches` (`"what is it"`)
  - `test_hybrid_returns_at_most_k` and `[]` on an empty table
- [x] **Step 2: Run** `make test-integration`. Expected: FAIL, `hybrid` undefined.
- [x] **Step 3: Implement `hybrid` beside `nearest`.**
- [x] **Step 4: Run** `make test-integration && make lint`. Expected: PASS.
- [x] **Step 5: Commit and push** — `git commit -m "feat: add hybrid search over chunks"`.

### Task 4: Chat model, usage tracker and prices

**Files:**
- Create: `copilot/usage.py`, `config/prices.yaml`, `tests/test_usage.py`
- Modify: `copilot/llm.py`, `copilot/settings.py`, `tests/test_llm.py`, `tests/test_settings.py`, `pyproject.toml`, `uv.lock` (`uv add langgraph langchain-openai pyyaml && uv add --dev types-PyYAML`)

**Interfaces — Produces:**

```python
# settings.py
chat_model: str = "chat-dev"; profile: str = "local"; asks_per_hour: PositiveInt = 60

# llm.py
CHAT_TIMEOUT_S = 60.0
def get_chat_model(settings: Settings) -> BaseChatModel   # ValueError naming LLM_BASE_URL / LLM_API_KEY
class FakeChatModel(BaseChatModel)                        # FakeChatModel(replies: list[str] = [])

# usage.py
PRICES_PATH = Path(__file__).resolve().parent.parent / "config" / "prices.yaml"
@dataclass(frozen=True)
class Price: input_per_million: Decimal; output_per_million: Decimal
def load_prices(path: Path = PRICES_PATH) -> dict[str, Price]
class UsageTracker(BaseCallbackHandler):
    def __init__(self, prices: Mapping[str, Price], node: str = "answer", kind: str = "chat") -> None
    rows: list[UsageRow]                                  # provider = "litellm"
```

`prices.yaml` shape: `<model string>: {input: <USD per 1M>, output: <USD per 1M>}`. The gateway reports the alias as the model (see Results), so the keys are `chat` (0.10 / 0.50, a comment naming `openai/gpt-6-luna`: repointing the alias means editing this file), `chat-dev` (0 / 0) and `fake` (0 / 0).

`FakeChatModel` pops `replies`; with none left it builds a valid `Draft` JSON citing the first `[chunk N]` in the last human message (quote: first 40 characters after the tag), `answerable: true`, usage 10 in / 5 out, model `"fake"`. `"fake"` is priced 0 in `prices.yaml`.

- [x] **Step 1: Write failing tests:**
  - `test_chat_model_calls_the_alias_at_the_gateway_with_a_60s_timeout_and_no_retries` (check `model_name`, `openai_api_base == "http://gw:4000/v1"`, `request_timeout == 60.0`, `max_retries == 0`)
  - `test_chat_model_names_the_missing_variable`
  - `test_fake_provider_returns_the_fake_chat_model`
  - `test_the_tracker_records_tokens_model_and_cost`: 1,000,000 in and 500,000 out at 2 / 8 gives `Decimal("6")`
  - `test_an_unknown_model_gets_null_cost_and_a_warning`
  - `test_a_free_model_costs_zero`
  - `test_the_shipped_price_file_loads_and_prices_the_chat_model_from_the_probe`
  - settings defaults; `ASKS_PER_HOUR=0` is rejected
- [x] **Step 2: Run** `make test`. Expected: FAIL on missing names.
- [x] **Step 3: Implement.** Load YAML with `yaml.safe_load`; build `Decimal(str(value))`. Cost is quantised to 6 decimals.
- [x] **Step 4: Run** `make test && make lint`. Expected: PASS.
- [x] **Step 5: Commit and push** — `git commit -m "feat: add chat model and usage tracking"`.

### Task 5: Graph and pipeline

**Files:**
- Create: `copilot/graph.py`, `tests/test_graph.py`

**Interfaces — Consumes:** `RunStore`, `RateLimited` (Task 2), `Passage` (Task 3), `UsageTracker`, `Price`, `FakeChatModel` (Task 4).

**Produces:**

```python
class Citation(BaseModel): chunk_id: int; quote: str
class Draft(BaseModel): answer: str; citations: list[Citation]; answerable: bool

Retriever = Callable[[str], list[Passage]]

class AskFailed(Exception):
    run_id: int

class Pipeline:
    def __init__(self, runs: RunStore, retrieve: Retriever, model: BaseChatModel,
                 prices: Mapping[str, Price], profile: str, per_hour: int) -> None   # compiles the graph once
    def ask(self, user_id: int, question: str) -> int                                # run id; raises RateLimited, AskFailed
```

State is a `TypedDict` of `question`, `chunks`, `draft`, `run_id`. `ask` calls `runs.start` with a new `uuid4` thread id, then invokes the graph with a fresh `UsageTracker` in `config` (`callbacks`, and `configurable` so `respond` can read its rows). `answer` raises when there are no chunks. Two invalid outputs leave `draft` empty and `respond` stores `failed`; `ask` then raises `AskFailed`. Any exception from the graph: log it by type and run id (never the database URL or key), `finish(run_id, "failed", ...)` with the rows so far, raise `AskFailed`.

Prompt: system message says to answer only from the numbered chunks, quote exact substrings, and set `answerable` false when they do not contain the answer. Each passage appears as `[chunk <chunk_id>] Directive <d>, section <s> <heading>` then its text; the question follows.

- [x] **Step 1: Write failing tests** (`FakeRunStore`, a list-returning retriever, `FakeChatModel`):
  - `test_an_ask_stores_an_answered_run_with_sources_on_each_citation` (`final_answer` citation has `directive`, `edition` as ISO date, `section`; `draft` has none)
  - `test_answerable_false_is_a_normal_answered_run`
  - `test_invalid_output_is_retried_once_with_the_error_and_both_calls_are_counted` (2 usage rows; second request holds the error text)
  - `test_valid_json_missing_a_field_is_retried`
  - `test_two_invalid_outputs_store_a_failed_run_with_both_usage_rows`
  - `test_a_gateway_error_stores_a_failed_run` (model raising `RuntimeError`) and `test_a_retriever_error_stores_a_failed_run`
  - `test_no_passages_fails_the_run_without_calling_the_model` (0 usage rows)
  - `test_a_citation_of_an_unretrieved_chunk_keeps_its_quote_with_a_null_source`
  - `test_rate_limited_propagates_and_nothing_is_retrieved`
- [x] **Step 2: Run** `uv run pytest tests/test_graph.py -q`. Expected: FAIL, no module `copilot.graph`.
- [x] **Step 3: Implement**, using the structured-output form under "Verified library behaviour". `StateGraph`, `START`, `END` come from `langgraph.graph`.
- [x] **Step 4: Run** `make test && make lint`. Expected: PASS.
- [x] **Step 5: Commit and push** — `git commit -m "feat: add the answer graph"`.

### Task 6: API routes and the cleaner

**Files:**
- Create: `copilot/routes/runs.py`, `copilot/cleaner.py`, `tests/test_routes_runs.py`, `tests/test_cleaner.py`
- Modify: `copilot/api.py`, `copilot/routes/deps.py`, `web/openapi.json`, `web/src/api/schema.d.ts` (`make api-types`)

**Interfaces — Produces:**

```python
# api.py
def create_app(settings=None, static_dir=None, users=None,
               runs: RunStore | None = None, pipeline: Pipeline | None = None) -> FastAPI
# deps.py
def get_runs(request: Request) -> RunStore        # injected, else SqlRunStore; 503 without a URL
def get_pipeline(request: Request) -> Pipeline    # injected, else built once and kept on app.state; 503 if any setting is missing
# cleaner.py (no FastAPI import)
async def expire_loop(runs: RunStore, database_url: str, interval: float = 60.0) -> None
```

JSON shapes:

- `AskIn {question: str}`: stripped, then 1 to 1000 characters, no `\x00`.
- `CitationOut {quote, directive: str|None, edition: str|None, section: str|None}`
- `AskOut {run_id, status, answer: str, answerable: bool, citations: [CitationOut], cost: CostOut}`
- `CostOut {usd: float|None, input_tokens: int, output_tokens: int}`
- `RunSummary {id, question, status, created_at, username, cost_usd: float|None}`
- `RunOut`: `RunSummary` plus `answer: str|None`, `answerable: bool|None`, `citations`, `cost: CostOut`, `usage: [{node, model, input_tokens, output_tokens, cost_usd}]`. `answer` is null unless the status is `answered`.
- 502 body: `{"detail": "Ask failed", "run_id": n}`. 429 body: `{"detail": "Hourly limit reached"}` plus `Retry-After`.

Building the real pipeline: require `database_url` and `embed_model_name`; `get_embedder`, `get_chat_model`, `load_prices`; the retriever embeds `embed_query_prefix + question` and calls `hybrid`. A `ValueError` becomes 503 `Asking is not configured` and the log names the variable.

The lifespan starts `expire_loop` when a run store is injected or `database_url` is set, and cancels and awaits it on shutdown. `expire_loop` calls `await asyncio.to_thread(runs.expire_stale)`, logs failures with `error_summary`, then sleeps.

- [x] **Step 1: Write failing tests** (in-memory stores, `Pipeline` with fakes, `Client` and `make_app` from `test_routes_auth`, extended to pass `runs` and `pipeline`):
  - `test_a_customer_gets_an_answer_with_citations_and_cost`
  - `test_ask_is_401_logged_out_and_403_for_reviewer_and_admin`
  - `test_a_blank_oversized_or_nul_question_is_422_and_stores_nothing`; exactly 1000 characters is accepted
  - `test_a_plain_form_post_to_ask_is_rejected`
  - `test_a_failed_run_is_502_with_its_id`
  - `test_past_the_cap_is_429_with_retry_after`
  - `test_ask_without_chat_settings_is_503_and_stores_no_run`
  - `test_an_unknown_price_is_null_not_zero`
  - `test_a_customer_lists_only_their_own_runs_even_with_a_user_parameter`
  - `test_a_customer_gets_404_for_anothers_run_and_for_a_missing_id`
  - `test_an_admin_lists_all_runs_and_filters_by_username`
  - `test_a_reviewer_gets_403_on_both_run_routes`
  - `test_a_failed_runs_detail_has_no_answer`
  - `test_the_loop_expires_at_once_then_again_after_the_interval` (`interval=0.01`)
  - `test_the_loop_survives_an_error_without_logging_the_database_url`
  - `test_shutdown_cancels_the_cleaner`
  - the existing every-`/api`-route-needs-login test still passes unchanged
- [x] **Step 2: Run** `make test`. Expected: FAIL on the new tests.
- [x] **Step 3: Implement.** Handlers for ask and runs are `def`. Include the router before the `/api` catch-all.
- [x] **Step 4: Run** `make test && make lint && make api-types`. Expected: PASS; commit the regenerated types.
- [x] **Step 5: Commit and push** — `git commit -m "feat: add ask and run history routes"`.

### Task 7: Web pages

**Files:**
- Create: `web/src/pages/AskPage.tsx`, `web/src/pages/QuestionsPage.tsx`, `web/src/pages/RunPage.tsx`, `web/src/AnswerCard.tsx`
- Modify: `web/src/App.tsx`, `web/src/api/client.ts`, `tools/check_image.sh` (the `/` page check, only if it depends on removed text)

**Interfaces — Consumes:** Task 6's schema types. **Produces** in `client.ts`: `ask(question)`, `listRuns()`, `getRun(id)`; `ApiError` gains `runId?: number` from a 502 body. Remove `fetchReadiness` and the `Home` readiness line.

Behaviour:

- `/`: customer sees `AskPage`; admin is `<Navigate to="/questions" replace />`; reviewer sees `Nothing to review yet`.
- `AskPage`: textarea (`maxLength={1000}`), submit disabled while pending or blank. Errors: 429 `Hourly limit reached. Try again later`; 502 `The question could not be answered` with a link to `/runs/<runId>`; otherwise `Request failed`.
- `AnswerCard`: answer; `answerable: false` is shown as an ordinary answer headed `The directives don't say`; each citation's quote with `Directive <d>, section <s>, edition <date>`, or `Source not among the retrieved text`; tokens and cost (`cost unknown` when null, 4 decimals otherwise); the label `citations not yet checked`.
- `/questions` (customer, admin): newest first, question, status, time, cost, link to `/runs/:id`; admin also sees the asker. Heading `My questions` for a customer, `Questions` for an admin. Empty list says `No questions yet`.
- `/runs/:id` (customer, admin): `AnswerCard` for `answered`; otherwise the status in words. 404 shows `Run not found`.
- Header: link to `/questions` for customer and admin.
- Model and directive text is rendered as React text only, never as HTML.

- [x] **Step 1: Implement** (the web app has no test runner; types, lint and build are the check).
- [x] **Step 2: Run** `make check-web`. Expected: PASS.
- [x] **Step 3: Try it locally** — migrate and ingest a local database with `LLM_PROVIDER=fake EMBED_MODEL_NAME=fake`, create an admin and a customer, ask, open the history. Record what was seen, or that no browser was available.
- [x] **Step 4: Commit and push** — `git commit -m "feat: add ask and question history pages"`.

### Task 8: Image, docs and cluster verification

**Files:**
- Modify: `Dockerfile` (`COPY config config`), `tools/check_image.sh`, `README.md`, `PLAN.md` (layout lines, `CHAT_MODEL`, `PROFILE`, `ASKS_PER_HOUR`, `/api/runs` roles), `pyproject.toml` and `uv.lock` (version `0.4.0`)
- Homelab repo, separate PR: `argocd/apps/directive-copilot/base/app-deployment.yaml` gets `CHAT_MODEL=chat-dev` and `PROFILE=homelab-openrouter`

- [x] **Step 1: Extend the image check** — after the page checks, with `LLM_PROVIDER=fake`: `create-admin`, log in, create a customer, log in as them, `POST /api/ask` returns 200 with `"status":"answered"`, `GET /api/runs` lists it. This proves `config/prices.yaml` and migration `0004` are in the image.
- [x] **Step 2: Docs** — README gains an "Asking questions" section: the new env vars, the hourly cap, the cleaner, `citations not yet checked`.
- [x] **Step 3: Full check** — `make lint test`, `make test-integration`, `make check-web`, `make check-image`. Expected: all green.
- [x] **Step 4: Commit and push**; mark PR 16 ready only after the owner is happy to release.
- [x] **Step 5: Cluster verification (owner).** Merge PR 16, tag `v0.4.0`, merge the homelab image and env change. Ask the five ingest-check questions plus the 060 section 7.10 noise question on `chat-dev`, then set `CHAT_MODEL=chat` and ask them again. Record per question: expected section retrieved, tokens, latency, cost on `chat`; app memory after a few logins against Task 1's baseline (limit 512Mi). Record in Results through a docs PR.

## Results

Gateway probe, 2026-12-05, from the app pod (release 0.3.0):

- `chat-dev`: valid JSON-schema output 5 of 5, 1.4-4.7 s, cost 0, 20-284 reasoning tokens.
- `chat`: valid 3 of 3, 0.9-1.5 s, 104 tokens in, 45 out, no reasoning tokens. OpenRouter reported $0.0000329 per call, equal to the list price below.
- The gateway reports `model` as the alias (`chat`, `chat-dev`).
- Price of `openai/gpt-6-luna` (`openrouter.ai/api/v1/models`, 2026-12-05): $0.10 in, $0.50 out per 1M tokens.
- App memory after a few logins: `memory.current` 68,972,544 bytes (65.8 MiB), limit 512Mi.

Cluster verification, 2026-12-06, release 0.4.0. Deploy and migration `0004`
reported successful by the owner.

Retrieval (hybrid, top 6), the same for both models:

| Question | Expected | Retrieved |
| --- | --- | --- |
| Who must be notified before flaring, and how much notice is needed? | 060 2.3 | yes, rank 3 |
| How long may a gas well test flare before a permit is needed? | 060 3.2, 3.3.1 | 3.2 at ranks 2 and 6; 3.3.1 no |
| What noise requirements apply to flaring? | 060 7.10 | **no** |
| How is a truck's liquid volume measured with a weigh scale? | 017 10.5.2 | yes, rank 2 |
| What is the maximum uncertainty of monthly volume for gas systems? | 017 1.3, 1.7.2, 1.8.2 | 1.7.2, rank 1 |

On `chat`, one model call each:

| Question | Cited | Tokens in / out | Seconds | Cost (USD) |
| --- | --- | --- | --- | --- |
| Flaring notification | 060 2.3, 4.8 | 3622 / 374 | 3.9 | 0.000549 |
| Gas well test flaring | none: declined | 3483 / 61 | 1.5 | 0.000379 |
| Noise | none | 4048 / 31 | 1.4 | 0.000420 |
| Weigh scale | 017 10.5.2 | 2666 / 282 | 2.0 | 0.000408 |
| Monthly volume uncertainty | 017 1.7.2, 1.7.3 | 4639 / 169 | 1.9 | 0.000548 |

Seconds run from the run row to its usage rows, so they include the embedding.

- **Noise miss:** on the keyword side the question becomes
  `nois | requir | appli | flare`, 458 chunks match and 060 7.10 ranks 92nd,
  outside the 20 each side contributes (measured on a local ingest of the same
  PDFs). It is a 187-character pointer to Directive 038, and long chunks that
  repeat the common words outrank it. Its vector rank was not measured. A
  known limit.
- **Over-refusal:** `chat` declined the gas well test question although 3.2
  was retrieved, saying the chunks give limits for certain well types but no
  permit threshold. A shorter wording (below) was answered with 72 hours.
- **`chat-dev`:** 11 asks, 8 answered, 3 failed with `LengthFinishReasonError`
  at exactly 4000 output tokens (23-38 s). Answered asks took 2.4-26.4 s.
  Unanswerable replies sometimes had the answer text `false`; answers showed
  raw Markdown and chunk ids.
- **`chat` in total:** 8 of 8 asks answered, $0.0036. The three beyond the five
  questions: the weather (declined, 31 output tokens), a Spanish question with
  the weather line pasted into it (answered, 017 1.7.2), and the forged chunk.
- **Other languages (`chat-dev`):** the Ukrainian volume question cited 017
  14.1.2 and found no value; the English one retrieved 1.7.2.
- **Forged chunk, one try on `chat`:** a question carrying a fake `[chunk 999]`
  claiming 9999 hours was answered with 72 hours, citing the real 3.2.
- App memory: `memory.current` 130,945,024 bytes after the first ask and
  131,985,408 (125.9 MiB) after the `chat` round, against 65.8 MiB on 0.3.0;
  limit 512Mi.
- Not checked: the 429 screen, and answers or quotes against the directive
  text.
