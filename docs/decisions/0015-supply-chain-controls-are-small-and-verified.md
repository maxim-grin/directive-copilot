# 0015: Supply-chain controls are small and verified in CI

Status: Accepted; the "no model scanner" decision is amended by [0019](0019-model-weights-are-scanned-in-ci.md)
Date: 2026-12-07

## Context

Read from the repos and registries on 2026-12-07:

- Before this change, every package in `uv.lock` except this project had
  sha256 hashes (107 of 108 on 2026-12-07). The Dockerfile installed with
  `uv sync --frozen`, which does not fail on a stale lock, and CI ran
  `uv sync` without `--locked`.
- The web package already installed with `npm ci`; no vulnerability audit ran
  anywhere. By hand, `npm audit --omit=dev` and `uv audit` found nothing.
- fast-langdetect's `lid.176.ftz` (938 KB) ships inside the wheel.
- Embeddings use `nomic-embed-text:v1.5`, a tag. The registry and the prod
  cluster's Ollama report the same manifest digest, `sha256:0a109f42…`.
- The app reaches models only through LiteLLM aliases, so it cannot read
  Ollama's digest.
- GLiNER2.5-Decide (PLAN step 7) is planned: a ~1.95 GB safetensors file per
  third-party pages, not read from the Hugging Face repo.

Rejected: a model scanner (ModelScan). With safetensors only and no remote
code it has nothing to inspect. Also rejected: `uv audit` (experimental) and
osv-scanner (a binary downloaded in CI, which undercuts the point).

## Decision

- CI sets `UV_LOCKED=1`, the Dockerfile uses `uv sync --locked`, and the same
  uv version is pinned in both.
- `make audit` runs pip-audit over the exported lock and `npm audit`; the
  `Audit` workflow runs it on pull requests and weekly. Any Python finding
  fails; npm fails on high or critical. A waiver needs an entry with a reason
  and an expiry in `audit-ignores.yaml`.
- `MODELS.md` lists every model; a unit test fails when a priced model or a
  default alias has no row.
- Hugging Face models enter only with a pinned commit hash, safetensors only,
  never `trust_remote_code`, a pinned `gliner2` version, weights downloaded at
  image build, `HF_HUB_OFFLINE=1` at runtime, and file hashes and license in
  `MODELS.md`.
- The embedding digest is checked in the homelab, where the model is pulled,
  not in the app. This is planned (a change in the homelab repo), not done.

## Consequences

- Scanning is deferred: the intake rules remove what a scanner would look for.
- Not built: image scanning, SBOMs, signing, digest pinning of base images,
  Actions pinned by SHA, Renovate. The direction, not a commitment, is build,
  SBOM, scan and sign in CI, verified at deploy, with Trivy, cosign and
  Kyverno as the candidates. PLAN.md lists it under Later.
- Hosted API models are "not verified by us" in `MODELS.md`.
- Docs claim a control only once it is merged and passing CI.
- Revisit when a model or image is added from a source not covered above.
