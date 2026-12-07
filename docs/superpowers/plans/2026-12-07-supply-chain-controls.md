# Supply-Chain Controls Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A stale lock fails CI and the image build, a vulnerability audit blocks, and every model has an inventory row kept honest by an offline test.

**Architecture:** PR A is workflow, Dockerfile and one `make audit` target backed by a small tested script. PR B is documentation plus one sync test. PR C (homelab repo) is not in this plan: it gets its own spec and plan there.

**Tech Stack:** uv 0.13.10, pip-audit (dev dependency), npm audit, GitHub Actions, pytest.

**Spec:** `docs/superpowers/specs/2026-12-07-supply-chain-controls-design.md`

## Branches

PR A lands on this branch, `feat/supply-chain-controls` (PR 27, retitle it when Task 3 is done). PR B is a new branch `feat/model-inventory` cut from this branch after Task 3, its PR opened as a draft against this branch's base once A merges (stacked until then).

## Global Constraints

- Every sentence in the README, `MODELS.md` and ADR 0015 describes only what is merged and passing CI when it lands.
- Tests touch no network; only the CI `audit` job does. The Makefile owns every command.
- uv is `0.13.10` everywhere it is pinned (Dockerfile and every `setup-uv` step).
- `audit.yml` has `permissions: contents: read`.
- Python audit findings block regardless of severity; npm blocks on `high` and `critical`.
- An audit ignore needs a non-blank reason and an unexpired ISO `expires` date, or the target fails.
- `MODELS.md` columns: model, purpose, source, version or digest, format, license, where it runs, where data goes, how verified. Data goes: API models "OpenRouter, then the provider"; local models "stays in the homelab".
- The embedding digest is `sha256:0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f`.
- Prod runs Ollama `0.40.19`.
- A change that makes an architectural decision adds an ADR (`0015`).
- Docstrings and type hints on every function; full-sentence test names; no task or plan references in code.

## Review Focus

- A stale `uv.lock` really fails `uv sync --locked` and `uv run` under `UV_LOCKED=1`; check by hand and report the output.
- An ignore entry with a blank, missing or whitespace-only reason, or a missing or past `expires`, fails the check; a malformed or empty ignore file does not silently pass.
- `npm audit` JSON with a high or critical finding blocks, a moderate one does not, an ignored advisory does not.
- The audit job fails closed: a network error from pip-audit or npm is a failure, not a pass.
- `MODELS.md` rows state nothing untrue today: GLiNER is marked planned, API models say "hosted API, not verified by us".

---

## File Structure

- A: `.github/workflows/ci.yml`, `.github/workflows/audit.yml` (new), `Dockerfile`, `Makefile`, `pyproject.toml` and `uv.lock`, `tools/audit.py` (new), `audit-ignores.yaml` (new), `tests/test_audit.py` (new), `README.md` (one Make line).
- B: `MODELS.md` (new), `tests/test_models_doc.py` (new), `docs/decisions/0015-supply-chain-controls-are-small-and-verified.md` (new), `README.md`, `PLAN.md`, `docs/superpowers/plans/2026-11-26-homelab-cluster-prep.md`.

### Task 1: Locked installs

**Files:**
- Modify: `.github/workflows/ci.yml`, `Dockerfile`

**Interfaces:** none.

- [x] **Step 1: Implement.** Add `env: UV_LOCKED: "1"` at workflow level in `ci.yml`. Add `version: "0.13.10"` under `with:` of every `astral-sh/setup-uv@v7` step. Change `uv sync --frozen --no-dev` to `uv sync --locked --no-dev` in the Dockerfile.
- [x] **Step 2: Verify by hand.** Make a throwaway copy of the repo in the scratchpad, append a line to `pyproject.toml` dependencies without re-locking, and run `UV_LOCKED=1 uv sync --group dev` and `UV_LOCKED=1 uv run true`: both must exit non-zero. Report both outputs. Then in the real tree run `make lint test` and `make check-image`; both pass.
- [x] **Step 3: Commit** `ci: fail on a stale lock and pin uv` (use `test`/`fix`/`chore` if the hook rejects `ci`), then push.

### Task 2: Audit script

**Files:**
- Create: `tools/audit.py`, `audit-ignores.yaml`, `tests/test_audit.py`

**Interfaces:**
- Produces:
  - `load_ignores(path: Path) -> dict[str, list[str]]`: reads `audit-ignores.yaml` shaped `python: [{id, reason}]`, `npm: [{id, reason}]`; returns ids per ecosystem; raises `ValueError` naming the entry when a reason is missing or blank, when `expires` is missing, not an ISO date, or in the past (today counts as valid), and for a malformed file. Accept an optional `today: date | None = None` parameter so tests pin the date.
  - `npm_blocking(report: dict[str, Any], ignored: set[str]) -> list[str]`: from `npm audit --json` output, the names of packages whose severity is `high` or `critical` and whose advisories (`via` entries that are objects, identified by their GHSA id from `url`) are not all ignored.
  - `npm_report_failed(report: dict[str, Any]) -> bool`: True when the report has an `error` key, or lacks `vulnerabilities` or `metadata` (`npm audit --json` returns valid JSON with an `error` object on network or registry failures, so valid JSON is not proof of a scan).
- `main() -> int`: runs the two audits (below), prints findings, returns 0 only if both pass.
- `audit-ignores.yaml` starts with both lists empty. Entries are `{id, reason, expires}`; `expires` is a required ISO date (`YYYY-MM-DD`).

- [x] **Step 1: Write failing tests** in `tests/test_audit.py`, no network and no subprocesses: `test_an_ignore_with_a_blank_reason_is_rejected`, `test_an_ignore_with_no_reason_is_rejected`, `test_a_malformed_ignore_file_is_rejected`, `test_ignore_ids_are_returned_per_ecosystem`, `test_an_expired_ignore_is_rejected`, `test_an_ignore_without_an_expiry_is_rejected`, `test_an_npm_error_report_fails_closed`, `test_an_npm_report_without_metadata_fails_closed`, `test_a_high_npm_finding_blocks`, `test_a_critical_npm_finding_blocks`, `test_a_moderate_npm_finding_does_not_block`, `test_an_ignored_npm_advisory_does_not_block`. Build the npm report dicts inline in the shape of `npm audit --json` (`vulnerabilities` keyed by package, with `severity` and `via`).
- [x] **Step 2: Run** `uv run pytest tests/test_audit.py -q`. Expected: FAIL.
- [x] **Step 3: Implement** `tools/audit.py`. `main` loads the ignores first, then: (a) writes `uv export --locked --no-emit-project --no-hashes` to a temp file and runs `pip-audit -r <file> --no-deps --disable-pip` (pip-audit 2.10.1 rejects `-r -`) with one `--ignore-vuln <id>` per Python ignore; any non-zero exit fails, including a network error; (b) runs `npm audit --omit=dev --json` in `web/` and feeds the parsed output to `npm_blocking`. Treat unparseable npm output, a non-JSON failure, or `npm_report_failed` as a failure, not a pass. Use `subprocess.run` with argument lists, no shell.
- [x] **Step 4: Run** the tests and `make lint test`. Expected: PASS.
- [x] **Step 5: Commit** `feat: add a dependency audit script`, then push.

### Task 3: Audit target, dependency and workflow

**Files:**
- Modify: `pyproject.toml`, `uv.lock`, `Makefile`, `README.md`
- Create: `.github/workflows/audit.yml`

**Interfaces:**
- Consumes: `tools/audit.py` `main`.
- Produces: `make audit`.

- [x] **Step 1: Implement.** `uv add --group dev pip-audit` (lock updates; commit `uv.lock`). Makefile target `audit` with a `##` help line, running `uv run python tools/audit.py`, and it needs `require-node`. `audit.yml`: `permissions: contents: read`; triggers `pull_request` and weekly `schedule` (cron, Monday); one job with checkout, `setup-uv` at `0.13.10`, `setup-node` 22, `uv sync --group dev`, `npm ci` in `web/`, then `make audit`; `UV_LOCKED: "1"` in env. README: add a `make audit` line to the Make list.
- [x] **Step 2: Verify.** Run `make audit` locally and report the real output. Show pip-audit fails closed: in the scratchpad, put a requirements line for an old vulnerable version (for example `urllib3==1.26.4`) in a file and run `pip-audit -r <file> --no-deps --disable-pip` and report the non-zero exit. `make lint test` passes.
- [x] **Step 3: Commit** `feat: audit dependencies in CI and weekly`, then push. Retitle PR 27 to `feat: lock and audit dependencies` and update its description; mark it ready only after the final review.

### Task 4: Model inventory and its test

**Files:**
- Create: `MODELS.md`, `tests/test_models_doc.py`

**Interfaces:**
- Produces: `MODELS.md` with one table, header columns exactly as in Global Constraints.

- [x] **Step 1: Write failing tests** in `tests/test_models_doc.py`, reading `MODELS.md` as text: `test_every_price_key_appears_in_the_model_inventory` (keys of `config/prices.yaml`, except `fake`), `test_every_default_model_alias_appears_in_the_model_inventory` (the defaults of `chat_model`, `judge_model`, `embed_model` in `Settings`, read from the model fields), `test_the_embedding_model_and_its_digest_appear_in_the_model_inventory` (`nomic-embed-text:v1.5` and the digest in Global Constraints), `test_the_inventory_has_every_required_column`.
- [x] **Step 2: Run** `uv run pytest tests/test_models_doc.py -q`. Expected: FAIL.
- [x] **Step 3: Write `MODELS.md`.** Rows: `chat`, `judge`, `chat-dev`, `embed`, fast-langdetect `lid.176.ftz` (938 KB, bundled in the wheel, runs in the app, how verified: hash in `uv.lock`), GLiNER2.5-Decide marked **planned** with the intake rules from the spec. Provider models come from PLAN.md's alias table. Licenses only where known; write "not checked" where not. Hosted API rows: how verified is "hosted API, not verified by us". The `embed` row: Ollama image `0.40.19`, digest, and "pinned by digest in the homelab once PR C merges; until then tag only" (edit this sentence in the PR C follow-up).
- [x] **Step 4: Run** the tests and `make lint test`. Expected: PASS. By hand, delete one model key from `MODELS.md` and see the test fail, then restore it.
- [x] **Step 5: Commit** `docs: add the model inventory and a sync test`, then push.

### Task 5: ADR, README, PLAN

**Files:**
- Create: `docs/decisions/0015-supply-chain-controls-are-small-and-verified.md`
- Modify: `README.md`, `PLAN.md`, `docs/superpowers/plans/2026-11-26-homelab-cluster-prep.md`

**Interfaces:** none.

- [ ] **Step 1: Write ADR 0015** from `docs/decisions/template.md`: status Accepted, today's date. Context carries the evidence from the spec. Decision: lock enforcement, audit, the inventory and test, the HF intake rules, the digest check in the homelab. Consequences: scanning is deferred because safetensors-only and no remote code leave nothing for ModelScan; the direction is build, SBOM, scan, sign in CI, verified at deploy, with Trivy, cosign and Kyverno named, not committed.
- [ ] **Step 2: README.** Add the section "Model and dependency supply chain": hashes in `uv.lock` and `--locked`; `npm ci`; `make audit` and its schedule; link to `MODELS.md`; one line on what is not covered. Say nothing about the homelab digest check unless PR C is merged.
- [ ] **Step 3: PLAN.md.** In milestone 7, the GLiNER rules from the spec. Add a "Later" list with every item from the spec's PR B bullet. In the cluster-prep plan, change Ollama `0.40.18` to `0.40.19`.
- [ ] **Step 4: Run** `make lint test`. Expected: PASS.
- [ ] **Step 5: Commit** `docs: add the supply-chain decision and policy`, then push. Open PR B as a draft.
