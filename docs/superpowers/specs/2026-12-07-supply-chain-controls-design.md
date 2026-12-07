# Model and dependency supply-chain controls: design

Three PRs, shipped in order: A (this repo, dependency gates), B (this repo,
model inventory and policy), C (homelab repo, embedding model digest). A
claim about a control is made only once its PR is merged and its CI is green.

## Intent

The owner was asked in an interview where the models come from and how they
are scanned, and could not answer well. The aim is a small set of controls
that exist in the repo, run in CI, and can be described exactly, plus a
written policy for what is not built yet.

## Evidence

Read from the repos and registries, 2026-12-07; nothing here is a
measurement of risk.

- `uv.lock`: 108 packages, 107 with sha256 hashes; the 108th is this project.
- `Dockerfile` installs with `uv sync --frozen`, which does not fail on a stale
  lock. Its base images (`node`, `uv`, `python`) are pinned by tag, not digest.
- `.github/workflows/ci.yml` runs `uv sync --group dev` in 5 jobs without
  `--locked`; `uv run` in the Makefile can re-lock silently. `setup-uv@v7` has
  no `version:`, so CI's uv differs from the Dockerfile's `0.13.10`. Every
  Action is pinned by major tag.
- The web package already installs with `npm ci` in the `web` CI job and the
  Dockerfile's web stage: a lock mismatch fails, and packages are checked
  against the lock's integrity hashes. PR A changes nothing there.
- No audit exists. Run by hand today: `uv audit` (experimental, so not
  adopted) finds nothing in 107 packages; `npm audit --omit=dev` finds nothing.
- `copilot/language.py` uses fast-langdetect's `lite` model: `lid.176.ftz`
  (938 KB) ships inside the wheel; the library's download path is for the
  large model only.
- Embeddings: homelab `ollama-deployment.yaml` sets
  `MODEL=nomic-embed-text:v1.5`, a tag. The registry's manifest for that tag
  today is `sha256:0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f`
  (weights blob `970aa74c…`, 274 MB). The prod cluster's Ollama reports the
  same digest for `nomic-embed-text:v1.5` (`/api/tags`, 2026-12-07).
- Homelab prod pins four images by digest in `prod/kustomization.yaml`:
  `ollama/ollama` 0.40.19, LiteLLM 1.111.1, pgvector 0.8.7-pg16, and this app.
  The cluster-prep plan here still says Ollama 0.40.18.
- The app reaches models only through LiteLLM aliases, so it cannot read
  Ollama's `/api/tags`.
- GLiNER2.5-Decide (PLAN step 7): third-party pages say a ~1.95 GB
  `model.safetensors`, Apache 2.0. Not read from the Hugging Face repo.

## Goals

- A stale `uv.lock` fails CI and the image build.
- A weekly and per-PR vulnerability audit that blocks on findings.
- One inventory of every model with its source, version or digest, format,
  license, where it runs and how it is verified, kept honest by an offline test.
- A written intake policy for Hugging Face models before GLiNER lands.
- The embedding model's digest checked where it can be: at pull time in the
  homelab.

## Non-goals and anti-goals

- No model scanner (ModelScan): with safetensors-only and no
  `trust_remote_code` it has nothing to inspect.
- No app-side or ingest-side digest check; the invariant that models are called
  only through LiteLLM aliases stays.
- Not today: `HOMELAB.md`, base images and Actions pinned by digest or SHA,
  Renovate, Trivy, SBOM, cosign signing, build provenance, Kyverno
  `verifyImages` (all recorded in PLAN.md under later work, with the reasoning
  in ADR 0015).
- Anti-goal: a sentence in the README, `MODELS.md` or a note to the
  interviewer that describes a control not merged and passing.

## Approaches

- **Digest check location.** (a) App or Ingest Job: rejected, breaks the alias
  invariant and cannot see Ollama. (b) A lock file here: rejected, duplicates
  the pin. (c) **Chosen:** the homelab init container that pulls the model,
  with the expected digest beside the model name.
- **Audit tool.** (a) `uv audit`: no new tool, but experimental; rejected.
  (b) `osv-scanner`: both lockfiles in one tool, but a binary downloaded in
  CI, which undercuts a supply-chain change. (c) **Chosen:** pip-audit as a
  dev dependency (hash-locked in `uv.lock`) on `uv export`, plus `npm audit`.
  pip-audit has no severity filter, so any Python finding blocks.
- **HF intake.** (a) A scanning step. (b) **Chosen:** policy that removes the
  risk: pinned commit, safetensors only, no remote code, downloaded at build,
  offline at runtime.

## Design

### PR A: dependency gates (this repo)

- `UV_LOCKED: "1"` in the workflow-level `env`, so every `uv sync` and
  `uv run` in CI fails on a stale lock. The Dockerfile's `--frozen` becomes
  `--locked`.
- Every `astral-sh/setup-uv` step gets `version: "0.13.10"`, the Dockerfile's
  version, so the two cannot drift silently.
- `pip-audit` joins the `dev` dependency group. `make audit` runs
  `uv export --locked --no-emit-project --no-hashes` to a temporary file, then
  `pip-audit -r <file> --no-deps --disable-pip` (pip-audit 2.10.1 rejects
  stdin), and `npm audit --omit=dev --audit-level=high` in `web/`. It
  exits non-zero on any Python finding and on a high or critical npm finding. A finding is waived only by an entry in an ignore file in the
  repo, and every entry carries a reason; the target fails on an entry with no
  reason. (Left to the builder: the file's format, and how `pip-audit` and
  `npm audit` take their ignore lists.)
- `.github/workflows/audit.yml`, with `permissions: contents: read`: a job that calls `make audit`, on
  `pull_request` and a weekly `schedule`, separate from `ci.yml` so the weekly
  run does not repeat the test jobs. Whether it is a required check is the
  owner's setting in GitHub.
- Tests: the ignore-file check (an entry without a reason fails; one with a
  reason passes) is a unit test with no network. The audit itself needs the
  network and runs only in CI.

### PR B: inventory and policy (this repo)

- `MODELS.md`, a table with one row per model: model, purpose, source,
  version or digest, format, license, where it runs, where data goes (API models: OpenRouter, then the provider;
  local models: stays in the homelab), how verified. Rows: the
  LiteLLM aliases `chat`, `judge`, `chat-dev`, `embed` and the provider model
  behind each (API models say "hosted API, not verified by us");
  `nomic-embed-text:v1.5` with its digest; fast-langdetect `lid.176.ftz`;
  GLiNER2.5-Decide marked planned. A row states only what is true today.
- An offline unit test: every model key in `config/prices.yaml`, every
  default alias in `Settings`, and the default `EMBED_MODEL_NAME` appear in
  `MODELS.md`. A model added in code without a row fails the test. (The
  aliases themselves live in the homelab repo; the test cannot see them.)
- README section "Model and dependency supply chain": the lockfile hashes and
  `--locked`, the audit, the model inventory link, and what is not covered.
  Written after PR A merges, so every sentence is true when it lands.
- ADR 0015, "Supply-chain controls are small and verified in CI": the
  decisions above, and why scanning is deferred in favour of the intake
  rules; it records the later chain (build, SBOM, scan, sign, verify at
  deploy) as the direction, not a commitment.
- PLAN.md step 7 gains the GLiNER rules: pinned commit hash, safetensors only,
  never `trust_remote_code`, pinned `gliner2` version, weights downloaded at
  image build, `HF_HUB_OFFLINE=1` at runtime, file hashes and license recorded
  in `MODELS.md`. PLAN.md gains a "Later" list:
  - `HOMELAB.md`; base images and Actions pinned by digest or SHA; Renovate;
  - one supply-chain PR (about 1 hour, all free): Trivy scans the app image
    in CI, failing on high or critical, ignores need a reason; the same tool
    writes a CycloneDX or SPDX SBOM that is attached to the release; cosign
    keyless signing in GitHub Actions (OIDC identity, no stored keys) signs
    the image by digest and attaches the SBOM as an attestation; optionally
    GitHub's build provenance attestation;
  - homelab, separate task (about 1 to 2 hours): Kyverno `verifyImages`, so
    only digest-pinned images signed by this repo's workflow are admitted.
  - Goal: build, SBOM, scan, sign in CI; verified at deploy.
- The stale Ollama version in the cluster-prep plan becomes 0.40.19.

### PR C: embedding digest (homelab repo)

- `pull-model.sh` takes `EXPECTED_DIGEST`. After `ollama show` or `pull`, it
  reads the model's digest from the local Ollama API, logs the expected and
  actual digests on a mismatch and exits non-zero, so the init container fails and the server never starts. The
  deployment sets `EXPECTED_DIGEST` next to `MODEL`.
- The value to pin is `sha256:0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f`,
  read from the prod cluster and equal to the registry's today.
- Its own spec, plan and PR in that repo, under that repo's rules. Its CI is
  what proves the script; this repo's CI cannot.

## Constraints

- Follow CLAUDE.md: branch first, draft PR once the spec is committed, push
  after each commit, the owner merges, ADR for the decision, Makefile owns the
  command (`make audit`), commit-message hook.
- Tests touch no network; only the CI audit job does.
- Subagents run on Sonnet.

## Left to the builder

The ignore file's name and format; exact `npm` and `uv` flags for the
ignores; the `MODELS.md` column wording; how the test finds the default aliases
in `Settings`.

## Tests

PR A: unit test for the ignore-file rule; the audit job passing in CI;
a deliberately stale lock fails `uv sync --locked` (checked by hand, reported).
PR B: the sync test passes, and fails when a model key is removed from
`MODELS.md` (checked by hand). PR C: in the homelab repo's own checks.
