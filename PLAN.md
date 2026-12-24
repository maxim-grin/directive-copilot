# Directive Copilot: plan

The design contract: scope, architecture, interfaces, data model, evaluation and
milestones. [README.md](README.md) covers running it, [CLAUDE.md](CLAUDE.md) working on
it, [docs/decisions/](docs/decisions/README.md) why, and [REFERENCES.md](REFERENCES.md)
the sources. **Built** and **planned** are marked where they differ.

A small RAG + review app that answers questions about Alberta Energy Regulator (AER)
directives, cites the exact clause, and sends doubtful answers to a human reviewer before
they are released. It tracks what every answer costs and measures its own quality with a
hand-written question set.

It runs **first on a homelab Kubernetes cluster** (one CPU-only mini PC; chat models are
hosted), then **on Azure** with the same image: only configuration and infrastructure
differ.

## Scope

**In scope**

- Directive 060 (flaring, incinerating, venting) and Directive 017 (measurement), current
  editions, as PDFs in `data/raw/`. More directives come later (see below).
- Ingestion: PDF → sections → chunks → embeddings → pgvector.
- A LangGraph workflow: retrieve, answer, grade, then respond or hold for review.
- A judge behind one interface, used by the grade step and by the evals.
- A web app: ask, my questions, review queue, user admin. **Planned:** `/evals` and `/costs`.
- About 30 hand-written eval cases with expected answers, required facts and sections.
- Token and dollar cost per model call, stored with each answer. **Planned:** infrastructure
  cost and an all-in cost per question.
- Two environments: **homelab** (built) and **Azure** (planned).

**Out of scope**

- SSO, self-registration, email, MFA, login lockout. An admin creates accounts
  ([spec](docs/superpowers/specs/2026-12-02-accounts-design.md)). Roles are separate:
  `customer` asks and sees their own history, `reviewer` only reviews, `admin` manages
  users and sees all runs but can't ask or review.
- Multi-tenant use, a document upload UI, cloud emulators.
- Self-hosted chat models: no GPU, and a CPU-only 8B model would take tens of seconds
  to minutes per answer at this prompt size.
- Any private or employer data. Only public AER documents.

## Environments

The same image runs in both. Everything that differs is an environment variable or
infrastructure.

**Homelab:** one shared mini PC (i5-10500T, 32 GB, no GPU) running Proxmox. The app is
on the Talos `prod` cluster, delivered by ArgoCD from the
[homelab](https://github.com/maxim-grin/homelab) repo, under `argocd/apps/directive-copilot/`
([ADR 0007](docs/decisions/0007-dev-cluster-destroyed-manifests-unchanged.md)).

| Concern                                | Homelab (built)                                                                                        | Azure (planned)                            |
| -------------------------------------- | ------------------------------------------------------------------------------------------------------ | ------------------------------------------ |
| Runtime                                | Kubernetes Deployment, Ingress with TLS                                                                | Container Apps                             |
| One-off tasks (migrate, ingest, evals) | Started by hand ([0010](docs/decisions/0010-ingest-is-started-by-hand.md)); migrations run in the sync | Container Apps Jobs                        |
| Database                               | Postgres 16 + pgvector, one StatefulSet on NFS, nightly `pg_dump`                                      | Postgres Flexible Server with `vector`     |
| Gateway                                | LiteLLM in the cluster; the app knows only aliases                                                     | LiteLLM as a Container App                 |
| `chat`                                 | GPT-6 Luna via OpenRouter, provider pinned                                                             | The same via Microsoft Foundry             |
| `judge`                                | Claude Haiku 5.5 via OpenRouter, provider pinned                                                       | The same via Microsoft Foundry             |
| `chat-dev`                             | A free OpenRouter model; for building only                                                             | Not deployed                               |
| `embed`                                | `nomic-embed-text` (768 dimensions) on Ollama, CPU                                                     | An Azure embedding model (1536); re-ingest |
| Secrets                                | Vault → Kubernetes Secret → env vars                                                                   | Container Apps secrets → the same env vars |
| Registry                               | GHCR                                                                                                   | Azure Container Registry                   |
| Deploy                                 | ArgoCD + Kustomize                                                                                     | Terraform (`azurerm`) in `deploy/azure/`   |

The app calls no Azure SDK for secrets, storage or models. Answers and the judge come
from different model families, so the judge isn't grading its own writing. Evals and the
demo run only on pinned paid models ([0001](docs/decisions/0001-homelab-first-config-only-move-to-azure.md),
[0005](docs/decisions/0005-hosted-llms-same-models-in-both-environments.md)).

## Stack

| Layer         | Choice                                                                                                                         |
| ------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| API           | Python 3.12, FastAPI, Pydantic v2                                                                                              |
| Orchestration | LangGraph, Postgres checkpointer for the review pause                                                                          |
| Models        | `llm.py`: `openai_compatible` (LiteLLM) or `fake` (tests)                                                                      |
| PDF           | `pdfminer.six`; sections by heading font and margin, checked against the PDF outline                                           |
| Storage       | PostgreSQL 16 + pgvector; keyword search ranks by BM25 ([0022](docs/decisions/0022-keyword-search-ranks-by-bm25.md))           |
| Web           | React + TypeScript (Vite), React Router; built to static files, served by FastAPI; API types generated from the OpenAPI schema |
| Packaging     | `uv`, multi-stage Dockerfile                                                                                                   |

## Workflow

```
question ─▶ retrieve ─▶ answer ─▶ grade ─▶ respond            (answered)
            10 passages  JSON +     quotes     │
            hybrid       quotes     + judge    └─▶ hold ─▶ review ─▶ respond   (pending_review → approved | edited | rejected | expired)
```

- **retrieve:** the 10 best passages by reciprocal rank fusion of vector and BM25 search
  ([0033](docs/decisions/0033-ten-passages-go-to-the-model.md)).
- **answer:** the model answers only from those passages and returns
  `{answer, citations[{chunk_id, quote}], answerable}`. If they don't hold the answer it
  says what it couldn't find and sets `answerable: false`. Output is validated with
  Pydantic, with one retry. The prompt's rules are in `SYSTEM_PROMPT` in `copilot/graph.py`.
- **grade:**
  1. Quote check, in code, before any judge: each quote must be in a retrieved chunk of
     the same directive and section, differing only as
     [0026](docs/decisions/0026-quotes-may-differ-in-whitespace.md) and
     [0037](docs/decisions/0037-quote-check-ignores-exponent-form-first-letter-case-and-one-ending-mark.md)
     allow. A failure holds the answer.
  2. The judge answers two yes/no questions: is the answer supported by the cited text,
     is it on topic. Anything but two yes holds the answer, and so does a reply that is
     neither ([0027](docs/decisions/0027-hold-when-the-judge-gives-no-verdict.md)).
  3. `answerable: false` skips the judge: refusing is the right behaviour.
     The model never rates its own confidence.
- **review:** a reviewer approves, edits (dropping citations only,
  [0017](docs/decisions/0017-reviewers-edit-by-dropping-citations-only.md)) or rejects. A
  run unreviewed after `REVIEW_TTL_HOURS` expires
  ([0014](docs/decisions/0014-unreviewed-runs-expire.md)).
- A question not in English is refused before any model call
  ([0012](docs/decisions/0012-english-only-questions-and-answers.md)).

## Judge

One interface (`copilot/judges/base.py`): `decide(question, fields) → Decision(p_yes, reason)`.

- **`LLMJudge`** (built, the default): Claude Haiku 5.5 through the `judge` alias. The
  provider sends no logprobs, so `p_yes` is 0 or 1
  ([0018](docs/decisions/0018-the-live-judge-returns-a-verdict-not-a-probability.md)).
  Its question and inputs are tuned in
  [0030](docs/decisions/0030-the-live-judge-keeps-its-question.md).
- **`FakeJudge`** (tests, and offline runs with `JUDGE=fake`).
- **Decision model** (planned): GLiNER2.5-Decide, an open-weight encoder that returns
  probabilities and runs on CPU in the cluster, as a second judge to compare. Its intake
  rules: pin the Hugging Face commit, safetensors only, never `trust_remote_code`, pin
  `gliner2`, download weights at image build with `HF_HUB_OFFLINE=1`, record hashes and
  licence in `MODELS.md`, scan with the pinned ModelAudit. Decision models are weak at
  arithmetic and counting, and several cases here are exactly that, so any comparison
  is broken down by case tag. The LLM judge stays the default unless a record says
  otherwise.

## Data model

Built; see `copilot/migrations/versions/`.

```
users      (id, username unique lower-case, password_hash, role, disabled_at)
documents  (id, directive unique, title, edition_date, source_url, sha256, normalizer_version)
chunks     (id, document_id, section, heading, text, tsv, embedding vector(EMBED_DIM), embed_model)
questions  (id, text, created_at)
runs       (id, question_id, user_id, thread_id, status, draft, grade, final_answer,
            judge, profile, created_at, resolved_at, seen_at)
           -- status: running | answered | failed | pending_review | approved | edited | rejected | expired
reviews    (id, run_id unique, decision, edited_answer, note, reviewer_id, created_at)
llm_usage  (id, run_id, eval_run_id, node, kind, provider, model, input_tokens,
            output_tokens, cost_usd, created_at)
```

`cost_usd` is stored when the row is written, at that day's prices. The LangGraph
checkpoint tables come from the library's `setup()` ([0013](docs/decisions/0013-human-review-uses-a-langgraph-checkpointer.md)).
**Planned:** `infra_costs` for infrastructure cost, and `eval_*` tables if `/evals` is
built (today a run is a JSON file in `evals/results/`).

The `embedding` column has a fixed size. Switching embedding models means a fresh
`chunks` table and a re-ingest; ingestion refuses to mix models.

## API

Every `/api` route needs a login except login and the health checks; a test fails if one
lacks the dependency. Roles don't inherit.

| Method           | Path                                    | Who                     | Purpose                                                                                                     |
| ---------------- | --------------------------------------- | ----------------------- | ----------------------------------------------------------------------------------------------------------- |
| POST             | `/api/auth/login`, `/logout`            | all                     | session cookie                                                                                              |
| GET              | `/api/auth/me`                          | any                     | `{username, role}`                                                                                          |
| GET, POST, PATCH | `/api/admin/users`, `/{id}`             | admin                   | list, create (temporary password shown once), role or disable                                               |
| POST             | `/api/admin/users/{id}/reset-password`  | admin                   | new temporary password                                                                                      |
| POST             | `/api/ask`                              | customer                | `{question}` → answer and cost, or a held run; 422 not English, 429 over `ASKS_PER_HOUR`, 502 with `run_id` |
| GET              | `/api/runs`, `/api/runs/{id}`           | customer own, admin all | history; detail with usage per call                                                                         |
| POST             | `/api/runs/{id}/seen`                   | customer                | clears a review-outcome notice                                                                              |
| GET              | `/api/reviews`, `/api/reviews/{run_id}` | reviewer                | held queue (paged); one run with chunk text                                                                 |
| POST             | `/api/reviews/{run_id}`                 | reviewer                | approve, edit or reject                                                                                     |
| GET              | `/healthz`, `/readyz`                   | open                    | liveness; readiness checks the database                                                                     |

**Planned:** `/api/evals/*` and `/api/costs`.

Web routes: `/login`, `/` (ask), `/questions`, `/runs/:id`, `/review`, `/review/:id`,
`/admin/users`. A rejected, expired or failed run shows a customer a card with "Ask this
again" (it fills the box and does not send); a reviewer or admin sees the exact status.

## Ingestion

`python -m copilot.ingest [--force] [paths…]`, started by hand. With no paths it takes
every PDF in `data/raw/`.

1. **Refuse** if `chunks` holds another `embed_model`.
2. **Skip** a file whose `sha256` is stored with chunks and a current
   `normalizer_version`; **refuse** an edition older than the stored one.
3. **Parse** with `pdfminer.six`: the directive number and title from the PDF's title,
   the edition from "Release date:" on page 1. Headings are found by font, size and
   margin and joined to their numbers; text between page headers and footers belongs to
   the nearest heading above. Boxes are ordered by page, row and left edge, and tables
   stay plain text. Superscripts are written `^n`. The file fails if an outline entry has
   no heading or a section number repeats. Text is normalised
   ([0020](docs/decisions/0020-normalize-directive-text-at-ingest.md)).
4. **Chunk** each section: at most 3,200 characters, longer ones split at a paragraph,
   sentence or word with about 400 characters of overlap; a captioned table stays whole
   ([0024](docs/decisions/0024-tables-stay-whole-in-chunks.md)).
5. **Embed** every chunk, then **replace** the directive's rows in one transaction under
   an advisory lock.

A second run with the same files and model changes nothing; a new edition replaces the
old one's chunks. Known limits: text inside images (formulas, 060's permit decision
tree) is not extracted; a table whose column is one text box is stored column by column
(017 Table 6.2); 060 Appendix 1 has two columns. `python -m copilot.search "<question>"`
prints the nearest stored chunks.

## Evaluation

`evals/cases.yaml`: 33 cases written by hand while reading the directives, checked
against the PDF, with `expected_sections` from the ingested edition. They mix
lookups, threshold and branch cases, sibling cases (one detail changed), cases for
requirements new in the latest edition, unanswerable cases (`answerable: false`) and
off-topic ones. The fields are `slug`, `level` (`curious`, `newhire` or `professional`),
`question`, `expected_answer`, `answerable`, `must_include`, `must_not_include`,
`expected_sections` and `tags`; `copilot/evals/cases.py` is the schema. Quote every
entry. A `must_include` or section entry may be a list, of which one is enough.

Each case is asked three times. Per attempt: **search** (every expected section is in
the retrieved chunks), **quotes** (each passes the app's own check), **facts** (each
`must_include` is in the answer, normalised, and no `must_not_include` is), **correct**
(the judge says it agrees with `expected_answer`), and the **outcome** (answered, held,
refused, failed, or error for an outage, which is not scored). An answerable case passes
when answered with facts and correct both right; an unanswerable one when refused. Totals
are never blended into one score.

`make eval` runs the real app from a checkout against the cluster's database, read-only
([0021](docs/decisions/0021-evals-run-from-a-working-tree.md)), and refuses `chat-dev` or
any free model. `make eval-compare` compares two saved runs. A result justifies a change
only as [0023](docs/decisions/0023-when-an-eval-result-justifies-a-change.md) says; each
baseline gets limits in its own record, the latest being
[0036](docs/decisions/0036-eval-limits-after-plain-answers.md). **Planned:** a Job for it,
and the `/evals` page with your own ✓/✗ label per result.

## Cost tracking

**Built:** a callback (`copilot/usage.py`) reads usage from every chat response in the
graph, and the judge reports its own. Each call is a `llm_usage` row, priced from
`config/prices.yaml` (keyed by gateway alias) when written, never recomputed. The answer
card shows tokens and dollars for the answer. A model with no price stores an unknown
cost.

**Planned:** infrastructure cost (`config/infra.<env>.yaml` estimates, written daily by a
CronJob into `infra_costs`; for Azure optionally actuals from Cost Management), and a
`/costs` page with LLM spend by node and model, infrastructure spend, and an all-in
cost per question next to the LLM-only one.

## Project layout

```
copilot/           api.py, graph.py (workflow), grading.py (quote check), runs.py, cleaner.py,
                   judges/, routes/, evals/, parse.py, chunks.py, ingest.py, search.py,
                   llm.py, usage.py, settings.py, migrations/, users.py, auth.py, language.py
config/            prices.yaml, model-pins.yaml
web/               Vite + React app (src/, tests/ run with Node); DESIGN.md has the rules
evals/             cases.yaml, neighbours.yaml, labels/, replay/, results/ (baselines only in git)
tools/             commit-message check, dependency and model audits, judge replay
data/raw/          the AER PDFs, baked into the image
docs/              decisions/ (ADRs), superpowers/ (specs and plans)
tests/             unit tests with a fake model and judge; integration tests need Postgres
```

**Planned:** `deploy/azure/` (Terraform), `services/decision/` (the decision model's
wrapper), `config/infra.<env>.yaml`.

## Config

All config is environment variables, read by `copilot/settings.py`. Defaults are in that
file; the ones that matter:

```
ENV=homelab              # local (default) | homelab | azure; anything but local makes the cookie Secure
PROFILE=homelab-openrouter
DATABASE_URL=postgresql+psycopg://...
AUTH_SECRET=...          # at least 32 characters; changing it signs everyone out
ADMIN_USERNAME / ADMIN_PASSWORD   # read only by `python -m copilot.users create-admin`
LLM_PROVIDER=openai_compatible    # | fake
LLM_BASE_URL, LLM_API_KEY         # LiteLLM
CHAT_MODEL=chat          # default chat-dev
EMBED_MODEL=embed, EMBED_MODEL_NAME=nomic-embed-text:v1.5, EMBED_DIM=768,
EMBED_DOC_PREFIX, EMBED_QUERY_PREFIX
JUDGE=llm                # | fake;  JUDGE_MODEL=judge
CONFIDENCE_THRESHOLD=0.5
ASKS_PER_HOUR=60         # one cap across all users
REVIEW_TTL_HOURS=72
```

**Aliases** (a ConfigMap in the homelab repo; on Azure `deploy/azure/litellm-config.yaml`):
`chat` → GPT-6 Luna and `judge` → Claude Haiku 5.5, both provider-pinned with low reasoning
effort; `chat-dev` → OpenRouter's free router; `embed` → `ollama/nomic-embed-text:v1.5`.
Zero data retention is off ([0008](docs/decisions/0008-zero-data-retention-off-for-now.md)),
so send nothing private. Buy OpenRouter credits by hand, about $15 at a time, auto top-up
off. Prices change in `config/prices.yaml` together with any alias repoint.

## Milestones

| #   | Milestone                                                                 | Status                                                                                                                 | Where                                                                                          |
| --- | ------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------- |
| 0   | Cluster prep: namespace, Postgres, Ollama, LiteLLM aliases, Vault secrets | Done                                                                                                                   | the homelab repo's `argocd/apps/directive-copilot/`                                            |
| 1   | Skeleton: API, migrations, web app, image on GHCR, ingress                | Done                                                                                                                   | `copilot/api.py`, `Dockerfile`, tags `v0.x`                                                    |
| 2   | Ingest two directives                                                     | Done                                                                                                                   | `copilot/ingest.py`, `parse.py`, `chunks.py`                                                   |
| 2a  | Accounts and roles                                                        | Done                                                                                                                   | `copilot/routes/auth.py`, `admin.py`, [0011](docs/decisions/0011-accounts-built-in-the-app.md) |
| 3   | Graph happy path with citations and run history                           | Done                                                                                                                   | `copilot/graph.py`, `routes/runs.py`                                                           |
| 4   | Grading and human review                                                  | Done                                                                                                                   | `copilot/grading.py`, `judges/llm.py`, `routes/reviews.py`                                     |
| 5   | Evals                                                                     | Partly: cases, runner, scoring, baselines and compare are done; the Job and the `/evals` page are not                  | `copilot/evals/`, `evals/`                                                                     |
| 6   | Token and cost tracking                                                   | Partly: usage rows, prices and the cost on each answer are done; infrastructure cost, the CronJob and `/costs` are not | `copilot/usage.py`, `config/prices.yaml`                                                       |
| 7   | Decision judge and comparison                                             | Partly: judge inputs, 75 hand marks and a replay tool exist; no decision service or `DecisionJudge`                    | `tools/replay_judge.py`, `evals/labels/`                                                       |
| 8   | Azure: provision                                                          | Not started                                                                                                            | no `deploy/` yet                                                                               |
| 9   | Azure: move and compare                                                   | Not started                                                                                                            |                                                                                                |

Milestone 7's note on trying Jev (a probability-returning judge, through LiteLLM's
`/v1/systemone`) and checking GLiNER's input limit against the longest cited texts is in
this file's git history.

## Definition of done

**Homelab**

| Item                                                                           | Proof                                                                                                                                                                                                                                                                   |
| ------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| ✓ Evals refuse `chat-dev` and any free model                                   | `tests/test_eval_preflight.py`                                                                                                                                                                                                                                          |
| ✓ Every answer shows its citations with quoted text, edition and a PDF link    | `web/src/AnswerCard.tsx`                                                                                                                                                                                                                                                |
| ✓ Unanswerable questions get a refusal, not a made-up answer                   | Every failure in both baselines was read by hand and none invents a rule, limit or step ([0036](docs/decisions/0036-eval-limits-after-plain-answers.md)); `flare-noise-limit`, `flaring-fine` and `new-battery-licence` refused in all 3 attempts of each, in both runs |
| ✓ A customer can ask, a reviewer review, an admin manage users, and not across | `tests/test_routes_runs.py::test_ask_is_401_logged_out_and_403_for_reviewer_and_admin`, `tests/test_routes_reviews.py`, `tests/test_routes_admin.py`, `tests/test_routes_auth.py::test_every_api_route_requires_login_except_login`                                     |
| ✓ Tests pass with a fake LLM and judge, no keys or cluster                     | `make test` (1,364 tests on 2026-12-24, no keys set); CI job in `.github/workflows/ci.yml`                                                                                                                                                                              |
| ✓ The footer carries the disclaimer                                            | `web/src/App.tsx`                                                                                                                                                                                                                                                       |
| ✓ The README has a "try this" section                                          | `README.md`, "Try it"                                                                                                                                                                                                                                                   |
| ☐ Sync into an empty namespace, then ingest, gives a working app               | not proven: needs a test on a fresh namespace                                                                                                                                                                                                                           |
| ☐ One sample question reliably goes to review                                  | not proven: `compare-volume-reporting` was held 3 of 3 in baseline 1 and not in baseline 2                                                                                                                                                                              |
| ☐ `/evals` shows real numbers and compares judges                              | not built                                                                                                                                                                                                                                                               |
| ☐ Every answer shows its tokens and cost split by node                         | the answer card shows the total; the split is only in `GET /api/runs/{id}`                                                                                                                                                                                              |
| ☐ `/costs` shows LLM, judge and infrastructure spend                           | not built                                                                                                                                                                                                                                                               |

**Azure** (none can be proved yet): the same image tag runs there; `terraform plan` shows no
drift; `terraform destroy` is clean; the public URL loads in under 3 s; `/evals` shows
the profile comparison; `/costs` shows Azure infrastructure cost.

## Next steps

In this order. Each gets its own record, and a change to the prompt or the search is
decided by 0023's rules.

1. **Passages:** test today's 10 passages against the same 10 plus 3 from question
   rewriting ([0033](docs/decisions/0033-ten-passages-go-to-the-model.md) shelved
   rewriting on the saved questions). Decide on unseen questions of mine, not the 33.
2. **Live judge:** compare a more careful question for the live judge with today's,
   building on [0030](docs/decisions/0030-the-live-judge-keeps-its-question.md).
3. **Browser tests:** a small browser test suite for the web app; today only pure
   functions are tested, and screens are checked by hand in light and dark and at phone
   width.
4. **Azure:** milestones 8 and 9.
5. **More directives:** see below.

## Later

**More directives**, after Azure, one or two at a time, each with its own baselines.
First 038 (noise) and 056 (licensing): the refusal cases `pumpjack-noise-complaint`,
`flare-noise-limit`, `new-battery-licence` and `new-well-talk-to-neighbours` ask about them
today and would become answerable. A bigger corpus means more similar text from unrelated
directives, so expect filtering by directive or topic. The welcome text, the off-topic
reply and "I couldn't find…" name the directives covered and change with the scope. A new
edition of an ingested directive should be detected and re-ingested.

**Supply chain** (direction only, [0015](docs/decisions/0015-supply-chain-controls-are-small-and-verified.md)):
base images and Actions pinned by digest; Trivy in CI with an SBOM; cosign keyless
signing by digest; in the homelab, Kyverno `verifyImages`.

**Stretch ideas:** rerank 30 passages with the decision model; feed reviewer edits back
as examples; tune `CONFIDENCE_THRESHOLD` from judge probabilities; trace runs with
Langfuse or OpenTelemetry; stream answers over SSE; managed identity on Azure.
