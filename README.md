# Directive Copilot

Ask a question about Alberta Energy Regulator (AER) directives and get a
short answer that cites the exact clause it came from. If the system isn't
confident, a person reviews the answer before you see it. Every answer shows
what it cost.

<!-- Two screenshots go here, side by side. Save them as docs/images/computer.png
and docs/images/phone.png, then replace this comment with:

| On a computer | On a phone |
| --- | --- |
| ![The answer page on a computer](docs/images/computer.png) | ![The answer page on a phone](docs/images/phone.png) |
-->

> Personal project, not legal or regulatory advice. Always check the current
> directive on [aer.ca](https://www.aer.ca).

## Why I built this

I live in Alberta, a Canadian province whose economy leans heavily on
developing its natural resources. One day I got curious: how does a person,
or a company, actually start developing a resource here, and who decides
what they're allowed to do?

That question led me to the [Alberta Energy Regulator](https://www.aer.ca)
and its directives: the documents that set the rules for everything from
licensing a well to flaring gas. They're thorough, but they're also long
walls of text, written for specialists who already know where to look.
Finding one specific answer can mean reading dozens of pages.

It struck me as a perfect use case for AI: keep the directives as the
single source of truth, but let people ask questions in plain language and
get a short answer that points to the exact clause it came from. And
because the subject is regulation, the system has to know when it isn't
sure and hand the question to a person instead of guessing.

## Status

In progress. It runs on my homelab Kubernetes cluster.

- **Works:** accounts, questions with quoted sources and cost, the judge, the review
  queue, the evals, and the web app in light and dark, on a phone too.
- **Not built yet:** the `/evals` page, infrastructure cost, the local decision model as a
  second judge, and the Azure deployment. Grafana replaces the planned `/costs` page.
  [PLAN.md](PLAN.md) has the milestones and what comes next.

## Results

From the last two full evals: 33 hand-written questions, each asked three times, 99
attempts a run, about $0.09 a run
([record 0036](docs/decisions/0036-eval-limits-after-plain-answers.md)).

|                                                         | Run 1    | Run 2    |
| ------------------------------------------------------- | -------- | -------- |
| Search finds the needed section                         | 48 of 66 | 48 of 66 |
| Answerable questions passed (right facts, judged right) | 37 of 66 | 33 of 66 |
| Questions with no answer in the directives, refused     | 19 of 24 | 18 of 24 |
| Off-topic questions refused                             | 9 of 9   | 9 of 9   |
| Answers held for review (of 99)                         | 18       | 22       |

What it is still bad at:

- **Wrong answers can be shown without review.** By the eval judge's marks, 6 answers
  in run 1 and 8 in run 2, out of 66, were released and wrong. The live judge checks
  that an answer matches the text that was found, not that search found the right text.
- **Search misses the section for 6 of the 22 answerable questions**, every time. They
  are everyday wordings such as "are companies even allowed to burn gas like that?".
  The model then answers without the section it needs.
- **It holds answers that may be right.** 18 and 22 of 99 answers were held for review.
  The eval judge marked 12 of the 18 and 15 of the 22 correct. Those are the judge's
  marks, not mine.
- **Scores move between runs.** One build scored 34, 40 and 44 of 66, so a single run
  proves little unless the gap is large.
- **It is a small test.** 33 questions I wrote myself, from directives I had read.

## What it does

- **Answers with citations.** Retrieval over the current editions of
  Directive 060 (flaring, incinerating, venting) and Directive 017
  (measurement). Every quote is checked against the source, and only
  harmless differences pass: spaces and line breaks, `^3` for `³`, the case of the first
  letter, and one mark at the end
  ([0037](docs/decisions/0037-quote-check-ignores-exponent-form-first-letter-case-and-one-ending-mark.md)).
- **Sends doubtful answers to a reviewer.** A judge gives two yes or no
  verdicts: is the answer supported by its citations, and is it on topic.
  Unless both are yes, the answer waits in a review queue to be approved,
  edited or rejected.
- **Measures itself.** A hand-written eval set scores correctness, citation
  accuracy and refusals. _Planned:_ comparing the LLM judge with a small local
  decision model, and the homelab with Azure on the same models.
- **Shows the cost.** Tokens and dollars per answer. _Planned:_ an all-in cost
  per question that includes infrastructure.

It runs on a homelab Kubernetes cluster first (one CPU-only mini PC; chat
models are hosted, through OpenRouter), and is designed to then run on
Azure with the same image, the same models through Microsoft Foundry, and
different configuration.

## How a question is answered

```mermaid
flowchart TD
    Q([Question in English]) --> R["Search finds 10 passages,<br/>by meaning and keywords"]
    R --> A["Chat model answers<br/>from those passages only"]
    A -- "nothing found" --> N(["Says it couldn't find it"])
    A -- "answer with quotes" --> C{"Quotes really<br/>in the passages?"}
    C -- no --> H[Held for review]
    C -- yes --> J{"Judge: supported<br/>and on topic?"}
    J -- "no, or unclear" --> H
    J -- yes --> O(["Answer with<br/>sources and cost"])
    H --> P{Reviewer}
    P -- "approves or edits" --> O
    P -- "rejects, or 72 h pass" --> X([No answer released])
```

## Architecture

```mermaid
flowchart LR
    U([Browser]) --> APP
    subgraph K8S["Homelab Kubernetes cluster"]
        APP["App<br/>FastAPI + LangGraph,<br/>serves the React pages"]
        ING["Ingest job<br/>PDF to passages"]
        DB[("Postgres + pgvector<br/>passages, runs, reviews")]
        GW["LiteLLM gateway"]
        OL["Ollama<br/>embeddings, on CPU"]
    end
    OR["OpenRouter<br/>GPT-6 Luna answers,<br/>Claude Haiku 5.5 judges"]
    PDF[/"AER PDFs<br/>Directives 017 and 060"/] --> ING
    ING --> DB
    ING --> GW
    APP --> DB
    APP --> GW
    GW --> OL
    GW --> OR
```

## Try it

Questions to ask once it's running:

- _We're flaring during a well test and the gas is about 2% H2S. Who do we
  notify, and how much notice do we need?_
- _Same well test, but the gas is 0.5% H2S. What changes?_
- _What's the flaring limit for a Saskatchewan well?_ (outside the
  directives, so it should decline)

## Run it locally

Prerequisites: `uv`, Node 22.18 or later and Docker.

> Run anything that migrates or tests against a local database container,
> never a port-forward to the cluster: the database there is the live one.

```bash
uv sync --group dev && uv run pre-commit install
npm --prefix web ci

# A throwaway Postgres + pgvector, reachable from this machine only
docker run -d --name directive-copilot-db -p 127.0.0.1:55432:5432 \
  -e POSTGRES_USER=copilot -e POSTGRES_PASSWORD=copilot \
  -e POSTGRES_DB=copilot pgvector/pgvector:pg16
export DATABASE_URL=postgresql+psycopg://copilot:copilot@127.0.0.1:55432/copilot
export AUTH_SECRET=local-dev-secret-at-least-32-characters   # the app will not start without it

uv run python -m copilot.migrate    # if refused, the database is still starting

# The first admin, to log in with (see Accounts)
ADMIN_USERNAME=admin ADMIN_PASSWORD=local-admin-password \
  uv run python -m copilot.users create-admin

# Ingest the PDFs in data/raw/ and search them. The fake embedder needs no model
# gateway and matches shared words, not meaning.
LLM_PROVIDER=fake EMBED_MODEL_NAME=fake uv run python -m copilot.ingest
LLM_PROVIDER=fake EMBED_MODEL_NAME=fake uv run python -m copilot.search \
  "Who must be notified before flaring?"

# Fake models and judge, so asking works with no gateway
LLM_PROVIDER=fake JUDGE=fake EMBED_MODEL_NAME=fake uv run fastapi dev copilot/api.py   # API on :8000
npm --prefix web run dev            # in another shell; Vite proxies to the API

docker rm -f -v directive-copilot-db   # when done
```

To ask a question, open the address Vite prints, log in as `admin`, create a
`customer` account, then log in with its temporary password: an admin can't ask.

The LangGraph checkpoint tables are created by the library's `setup()`, which
revision 0006 and `python -m copilot.migrate` both call; see ADR 0013.

Configuration is environment variables only. The migration needs only
`DATABASE_URL`. The app needs only `AUTH_SECRET` to start, and `DATABASE_URL`
for anything beyond `/healthz` and the static page. Ingest,
search and asking also need `EMBED_MODEL_NAME` and, unless both `LLM_PROVIDER=fake` and `JUDGE=fake`,
`LLM_BASE_URL` and `LLM_API_KEY`; without them `/api/ask` returns 503. The Config section of
[PLAN.md](PLAN.md#config) lists the rest, including what later features add.

Chunks from two embedding models never share a table: to switch from fake to
real embeddings, start with a fresh database.

## Accounts

Every `/api` route needs a login except the login route and the health checks.
Accounts are created by an admin; there is no self-registration. Three
env vars matter:

- `AUTH_SECRET`: signs session tokens, at least 32 characters.
- `ADMIN_USERNAME` and `ADMIN_PASSWORD`: read only by the first-admin command,
  `ADMIN_PASSWORD` at least 12 characters.

Create the first admin once per migrated database (a re-run changes nothing if
an admin exists). The command needs `DATABASE_URL`, `ADMIN_USERNAME` and
`ADMIN_PASSWORD`; in the image, leave out `uv run`:

```bash
uv run python -m copilot.users create-admin
```

`create-admin` also recovers when no admin is enabled, with a new
`ADMIN_USERNAME`: a disabled admin's name is refused as a duplicate. Two
admins demoting each other can leave zero admins; the same command fixes that.

The session cookie is `Secure` whenever `ENV` is not `local`, and `local` is
the default, so a deployment must set `ENV` (the homelab sets `homelab`; Azure
must set one too).

A password reset does not end the user's existing sessions. Re-enabling a user
within 8 hours revives their old token; a disable takes effect on the next
request.

To rotate `AUTH_SECRET`, change it in the environment and restart the app.
Every session is signed out, and everyone logs in again.

An admin can manage users and see all runs, but can't ask or review. To try
the demo as a customer, the admin creates a second, customer account and logs
in with that.

## Asking questions

`POST /api/ask` answers a question from the retrieved chunks and stores a run.
Only the `customer` role may ask; admins and reviewers get 403. Each run keeps
its status, answer, citations and one usage row per chat call the model replied
to, priced when the row is written. The question's embedding call is not
recorded, and a chat call that failed without a reply adds no row. `GET /api/runs` lists them.

A question must be 10 to 500 characters after trimming; otherwise 422 from the
request validation, nothing stored. The ask page enforces the same limits.

Answers are in English only. A question the language check finds to be another
language (top language not English, score at least 0.7) gets 422 with
"Sorry, I couldn't understand your question. Could you please rephrase it?" before any
model call; nothing is stored or spent. Words containing a digit, such as `e3` or
`H2S`, are ignored. A Latin-script question of fewer than 3 words is never
refused, so some short non-English reaches the model. If the language check
itself fails, the question is let through.

- `CHAT_MODEL`: the LiteLLM alias that answers. Default `chat-dev` (a free
  model, for building); set `chat` for a paid model.
- `JUDGE`: `llm` (default) grades answers through the LiteLLM alias in
  `JUDGE_MODEL` (default `judge`); `fake` approves everything, offline only.
- `JUDGE_MODEL`: the LiteLLM alias that judges.
- `CONFIDENCE_THRESHOLD`: 0 to 1, default 0.5 (a guess, to be set from
  measurement). An answer graded below it is held as `pending_review` and
  not shown.
- `PROFILE`: a label stored on each run so deployments can be told apart.
  Default `local`.
- `ASKS_PER_HOUR`: a cap on asks by all users together, default 60. Runs
  started in the last hour count, whatever their status; over the cap the
  API returns 429 with `Retry-After`.
- `REVIEW_TTL_HOURS`: how long a run may wait for review before it
  expires, default 72. Must be a positive integer.

Prices are keyed by the model name the gateway reports, which is the alias
(`chat`, `chat-dev`, `judge`), not the provider's model. Repointing an alias in LiteLLM
means editing `config/prices.yaml` too. A model with no price stores a run with
an unknown cost, and that run's total is shown as unknown.

A run still `running` after 10 minutes is marked `failed`. The app checks every
minute, so a run whose process was lost ends up there.

Citations are checked before any judge runs: each quote must be in the chunk it
names, or in another retrieved chunk of the same directive and section, and may
differ only as [0037](docs/decisions/0037-quote-check-ignores-exponent-form-first-letter-case-and-one-ending-mark.md)
allows (the citation then points at that chunk). An answer with a citation that fails
the check is held for review, and only citations that pass are released.

An answer is also held when the judge replies with neither yes nor no. If the
judge cannot be reached, the run fails.

## Reviewing

A reviewer's home is the paged queue of held answers at `/review`, oldest
first, with a "Load more" button. Each opens at `/review/:id`, showing the
draft, the judge's grade, and each cited chunk once, with every quote from it
highlighted, the directive's PDF link once, and a note for each quote that is
checked or not found. The queue shows the first 200 characters of each draft,
cut at a word.
A reviewer approves, edits or rejects, with an optional internal note that
customers never see. An edit may drop citations but never add one, and the
edited text is not re-checked. `GET /api/reviews` returns
`{items, total, next_cursor}` and `GET /api/reviews/{run_id}` returns one held
run with chunk text; both are reviewer-only.

## Web app

All styles are in `web/src/styles.css`, with the rules for new screens in
[web/DESIGN.md](web/DESIGN.md). There is no CSS framework. The two fonts (Bricolage Grotesque and Inter) are files in
`web/public/fonts`, so nothing loads from another host. The
header has an Auto / Light / Dark switch; Auto follows the system, and the
choice is remembered in the browser. `make check-web` checks formatting, types
and the build, and runs the few tests in `web/tests` with Node. There is no browser
test suite, so look at a new screen in light and dark and at phone width.

## Metrics for Grafana

Role `metrics_reader` reads the `metrics` schema and nothing else: views `metrics.runs`,
`metrics.usage` and `metrics.passages` (directive and section only, no chunk text or ids),
never a question, answer, quote, note or user. It is `NOLOGIN`,
read-only, with a 10 s statement timeout. Until the owner gives it `LOGIN` and a
password by hand (from Vault), nobody can connect as it.

- `cost_usd` is NULL whenever `cost_unknown` is true (no usage, or any call with an
  unknown price). A panel should sum `cost_usd` over runs where `cost_unknown` is false; `sum()` and
  `avg()` skip NULL costs.
- `seconds_to_answer` is `finished_at` minus the run's creation: the app's own time,
  never the reviewer's. Runs from before migration 0010 have no `finished_at`, so for
  them it is the first usage row (saved together when the answer finished) minus creation.
- `search_seconds`, `answer_seconds` and `grade_seconds` time each step; NULL if it
  never ran. `failure_reason` is an error type name plus ` status N`, or a fixed word
  (`InvalidModelOutput`, `StaleRun`), never a message. A swept stale run that later
  finishes keeps `StaleRun`, so filter failure panels on `status` too.
- `was_held` is true or false for every run with a grade and NULL only for a run
  without one; `held_reason` is NULL when not held.
- Older refusals with other wording count as "couldn't find", not off-topic.

## Restore from a backup

Tested on a throwaway database beside the live one. Replacing the live database is
untried; there are no steps for it here.

Start a one-off pod in `directive-copilot` with the overlay's pgvector image (full tag
and digest), `runAsUser: 999`, the restricted security context, claim `postgres-backup`
mounted read-only, `PGHOST=postgres`, `PGUSER=copilot` and `PGPASSWORD` from Secret
`directive-copilot-db`. Then, in the pod:

```bash
createdb copilot_restore
```

Create the role before restoring. A dump records `GRANT ... TO metrics_reader` but not
the role or its settings, so without the role `pg_restore --exit-on-error` stops at the
first `GRANT`. From your machine, in the repo:

```bash
kubectl -n directive-copilot exec -i <pod> -- psql -v ON_ERROR_STOP=1 -d postgres -f - < copilot/metrics_role.sql
```

Then, in the pod:

```bash
pg_restore --exit-on-error -d copilot_restore <newest dump in the backup claim>
psql -d copilot -tAc 'select count(*) from documents'        # compare with copilot_restore
psql -d copilot_restore -tAc 'select count(*) from documents'
psql -d copilot -tAc 'select count(*) from chunks'
psql -d copilot_restore -tAc 'select count(*) from chunks'
dropdb copilot_restore
```

- `copilot` is the image's `POSTGRES_USER`, a superuser, so it can create roles.
- The role file never runs `ALTER ROLE ... NOLOGIN`, only `CREATE ROLE ... NOLOGIN`
  when the role is missing. Running it on the live server cannot lock Grafana out.
- `LOGIN` and the password do not come back with a restore. Set them again by hand
  from Vault.
- `make restore-check` proves the steps on two throwaway Docker servers: the restore
  fails without the role file and works with it. It is not part of `make test`.

## Source documents

The PDFs in `data/raw/` are published by the
[Alberta Energy Regulator](https://www.aer.ca) (AER), downloaded from aer.ca.
The MIT license of this repository does not cover them. The AER permits
non-commercial reproduction with the AER credited as the source and due
diligence to ensure accuracy
([copyright and disclaimer](https://www.aer.ca/copyright-and-disclaimer));
the reuse here is non-commercial and educational.
This project is not affiliated with or endorsed by the AER, and its copies are
not official versions.

## Checks

```bash
make help              # list targets
make lint              # formatting, lint and types; the commit hooks check these too
make test              # unit tests; the pre-push hook runs this, CI adds test-slow
make check-web         # frontend checks + generated API types up to date
make check-infra       # for the planned Azure setup; fails until deploy/azure exists
make test-slow         # parses the real directive PDFs, about 90 s; CI runs it too
make test-integration  # needs DATABASE_URL (local Postgres + pgvector)
make audit             # known vulnerabilities in locked Python + npm deps
make scan-models       # fetch the pinned embedding weights, scan with ModelAudit
make check-image       # build the image and smoke test it (Docker)
make restore-check     # prove the restore steps on two throwaway servers (Docker, about 8 s)
make eval              # score the question set; real models, costs money
make eval-compare      # compare two saved eval runs; calls nothing
```

`make test-integration` creates and drops databases and roles on the server in
`DATABASE_URL`, so point it at the local container only.

The same targets run in Claude Code hooks, pre-commit and CI, except `make eval`,
which nothing runs by itself.

## Evals

`make eval` asks every question in `evals/cases.yaml` three times through the
app's own pipeline and scores the answers. **It calls paid models**: a full run is
33 cases × 3 = 99 questions, about $0.09 by the app's own count. It reads the
cluster's database without writing to it
([ADR 0021](docs/decisions/0021-evals-run-from-a-working-tree.md)).

The cases are written by hand; [PLAN.md](PLAN.md#evaluation) has the
format. In two other terminals, forward the database and the gateway:

```bash
kubectl -n directive-copilot port-forward svc/postgres 5432:5432
kubectl -n directive-copilot port-forward svc/litellm 4000:4000
```

Open a terminal for this only, and close it when done: it points at the live
database. **Never run migrations, ingest or tests in it**; only the evals open the
database read-only. There, set `LLM_API_KEY`, `DATABASE_URL` (as
`postgresql+psycopg://<user>:<password>@127.0.0.1:5432/copilot`, with any `@` or
`/` in the password percent-encoded) and `LLM_BASE_URL` (`http://127.0.0.1:4000`).
`make eval` sets every other setting to the homelab's value. Commit first, or the
run is recorded as having uncommitted changes. Then:

```bash
make eval                                             # a full run
make eval REPEAT=1                                    # ask each question once
make eval AGAINST=evals/results/baseline-1.json       # run, then compare
make eval CASES=/path/to/questions.yaml               # another question file
make eval-compare OLD=evals/results/a.json NEW=evals/results/b.json
make rewrite-probe                                    # search only: prints calls and cost, calls nothing
make rewrite-probe RUN=1                              # the paid run; FIRST=1 for four questions
make rewrite-probe REWRITES=evals/replay/rewrite-probe-rewrites.json RUN=1   # replay saved rewrites, no chat calls
```

It checks the case file, the database and the gateway before the first paid call,
and prints where it saved the run, as `evals/results/<time>.json`. Git ignores
those files, except a baseline. Copy both baseline runs after the second one ends,
or the first copy makes the second run count as having uncommitted changes:

```bash
cp evals/results/<first>.json evals/results/baseline-1.json
cp evals/results/<second>.json evals/results/baseline-2.json
```

An outage or Ctrl-C leaves an incomplete run, which is saved but cannot be
compared. Ctrl-C waits for the call in progress, up to a minute.
`python -m copilot.evals` exits 0 for a complete run, 1 for an incomplete one and 2
if it did not start; `make` turns any failure into 2.

## Model and dependency supply chain

- Python: `uv.lock` records a sha256 hash for each package. CI sets
  `UV_LOCKED=1` and the Dockerfile runs `uv sync --locked`, so a stale lock
  fails CI and the image build. CI and the Dockerfile use the same pinned uv
  (0.13.10).
- Web: `npm ci` in CI and the image build fails on a lock mismatch.
- `make audit` runs pip-audit over the locked Python set and `npm audit` over
  the web production dependencies. Any Python finding fails it; for npm, high
  and critical do. The `Audit` workflow runs it on every pull request and
  Mondays 06:00 UTC. A finding is waived only by an entry in
  `audit-ignores.yaml` with a reason and an expiry date.
- [MODELS.md](MODELS.md) lists every model with its source, version or digest,
  license and how it is verified. A unit test fails when a priced model or a
  default alias has no row.
- `make scan-models` fetches the pinned embedding weights by digest, checks the
  sha256 and scans file structure and metadata with ModelAudit 0.2.59 (not the
  weights' behaviour). The `Audit` workflow runs it on every pull request and
  Mondays 06:00 UTC, and fails if the homelab's digest differs from
  `config/model-pins.yaml`. See ADR
  [0019](docs/decisions/0019-model-weights-are-scanned-in-ci.md).
- GitHub Actions are pinned to full commit SHAs, and Dependabot proposes
  updates weekly. The homelab's init container checks the embedding weights'
  sha256 against a pinned value on every start.
- Not covered: image scanning, SBOMs, image signing, and pinning base images
  by digest. See ADR [0015](docs/decisions/0015-supply-chain-controls-are-small-and-verified.md).

## Release

A release is a version tag here, then an image bump in the `homelab` repo,
which deploys the app.

1. Merge the work, including a new `version` in `pyproject.toml` (and the
   `uv.lock` that `uv lock` writes for it), through a pull request.
2. Tag that commit on `main` with the same version and push the tag. CI
   rejects a tag that does not match, and publishes
   `ghcr.io/maxim-grin/directive-copilot:<version>`.

   ```bash
   git switch main && git pull
   git tag v0.2.0 && git push origin v0.2.0
   ```

3. Check the package's visibility on GitHub and make it public if it is not:
   the cluster pulls without credentials.
4. In `homelab`, bump the image tag and digest and merge. The sync migrates
   the database and rolls out the app.

## Docs

| File                                        | For                                                                 |
| ------------------------------------------- | ------------------------------------------------------------------- |
| [PLAN.md](PLAN.md)                          | Design contract: architecture, data model, evals, costs, milestones |
| [CLAUDE.md](CLAUDE.md)                      | How agents (and people) work on the repo                            |
| [web/DESIGN.md](web/DESIGN.md)              | Web design rules: tokens, type, components, states                  |
| [docs/decisions/](docs/decisions/README.md) | Architecture decision records                                       |
| [REFERENCES.md](REFERENCES.md)              | Sources: regulations, frameworks, models, cloud docs                |
