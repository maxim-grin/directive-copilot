# Model Scan Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A CI job fetches the digest-pinned embedding weights, verifies their sha256, scans them with a pinned ModelAudit, and fails on any unwaived finding; the pin has one source in this repo and the homelab's copy cannot drift silently.

**Architecture:** One pin file (`config/model-pins.yaml`) read by one tested module (`tools/scan_models.py`). Pure functions (pin loading, hash check, report judging, drift comparison) are unit-tested offline; a thin `main` does the downloads and the subprocess. A new `scan` dependency group holds ModelAudit; a new job in `audit.yml` runs `make scan-models`.

**Tech Stack:** Python 3.12, uv 0.13.10 (locked), `modelaudit==0.2.59`, GitHub Actions, pytest.

**Spec:** `docs/superpowers/specs/2026-12-08-model-scan-design.md`

## Global Constraints

- Only the CI job and `make scan-models` touch the network; unit tests use none (`pytest-socket` enforces it).
- ModelAudit is pinned `==0.2.59` in a new `scan` dependency group, hash-locked in `uv.lock`; `UV_LOCKED=1`; uv `0.13.10`; every `uses:` is a full commit SHA with the tag in a comment; `permissions: contents: read`.
- Every ModelAudit subprocess gets `PROMPTFOO_DISABLE_TELEMETRY=1` and `NO_ANALYTICS=1` in its environment explicitly, whatever the parent env holds. Subprocesses use argument lists, no shell.
- Fail closed: a hash mismatch, a download or fetch error, an unparsable report, a non-JSON or missing report, exit code other than 0 or 1, `has_errors` or `incomplete_coverage` true, or an unwaived finding is a failure. `success` in the report is true even with findings: never read it.
- A finding is an `issues` entry whose `severity` is not `debug` or `info` (so `warning`, `critical` and any unknown value block). Its waiver id is its `rule_code`.
- Waivers are a new `models:` list in `audit-ignores.yaml`; an entry needs a non-blank `reason` and an unexpired ISO `expires`, as for `python` and `npm`. A file without a `models` key still loads (empty list).
- The pin: `embed`, tag `nomic-embed-text:v1.5`, registry repo `library/nomic-embed-text`, manifest digest `sha256:0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f`, weights digest `sha256:970aa74c0a90ef7482477cf803618e776e173c007bf957f635f1015bfcfef0e6` (274,290,656 bytes). Digests must match `sha256:` plus 64 lowercase hex.
- Blob URL: `https://registry.ollama.ai/v2/<registry_repo>/blobs/<weights_digest>` (anonymous, redirects to a CDN; https only; cap the download at 400 MB).
- Homelab file for the drift check: `https://raw.githubusercontent.com/maxim-grin/homelab/main/argocd/apps/directive-copilot/base/ollama-deployment.yaml`; the value is the line after `- name: EXPECTED_WEIGHTS_DIGEST`.
- Every sentence in README, `MODELS.md`, ADR 0019 and PLAN.md describes only what is merged and passing when it lands, and calls the scan a check of file structure and metadata, never of the weights' behaviour or content.
- Type hints and docstrings on every function; full-sentence test names; no task or plan references in code; commit subjects at most 50 characters, types `feat`/`fix`/`docs`/`test`/`chore` (not `ci`); push after every commit.

## Verified syntax (run 2026-12-08, modelaudit 0.2.59)

- `modelaudit scan <path> --format json --output <report.json>`: exit 0 no issues, 1 issues found, 2 errors during scanning.
- Report keys include `issues` (list), `has_errors`, `incomplete_coverage`, `success`, `files_scanned`, `bytes_scanned`, `scanner_names`. An issue has `message`, `severity` (`debug`, `info`, `warning`, `critical`), `rule_code` (e.g. `S201`), `type`, `location`, `details`.
- On the real blob: exit 0, `issues: []`, scanner `gguf`, 4 checks passed, 2.96 s, "Size: 738.94 KB" (header and metadata, not tensor data).
- A pickle calling `os.system`: exit 1, one `critical` issue, `rule_code` `S201`.
- `uv export --locked --no-emit-project --no-hashes` omits non-default groups unless `--all-groups` (or `--group scan`) is given; the vulnerability audit must still see `modelaudit` and its dependencies.

## Review Focus

- A blob whose sha256 differs from the pin (cache poisoned, registry changed) fails before the scanner runs, including on a cache hit: the hash is recomputed every run.
- A report with `success: true` but a `warning` or `critical` issue blocks; an `info` issue alone does not; the same issue waived by an unexpired `models` entry does not block; an expired waiver fails the run.
- ModelAudit exit 2, a missing or truncated report file, JSON without an `issues` list, `has_errors` or `incomplete_coverage` true: all fail.
- The drift check fails when the homelab value differs, is absent, is malformed, or the fetch fails; it passes only on an exact match.
- The download stops at the size cap, and a redirect to a non-https URL is refused; no key or token reaches a log line.

---

## File Structure

- `config/model-pins.yaml` (new), `tools/scan_models.py` (new), `tests/test_scan_models.py` (new).
- `tools/audit.py` (`models` ignores; export `--all-groups`), `audit-ignores.yaml`, `tests/test_audit.py`.
- `pyproject.toml`, `uv.lock` (the `scan` group), `Makefile` (`scan-models`), `.github/workflows/audit.yml` (job `scan-models`).
- `tests/test_models_doc.py`, `MODELS.md`, `README.md`, `PLAN.md`, `docs/decisions/0019-*.md` and its index row.

### Task 1: The pin file, one source

**Files:**
- Create: `config/model-pins.yaml`, `tools/scan_models.py` (only `Pin` and `load_pin` here), `tests/test_scan_models.py`
- Modify: `tests/test_models_doc.py`

**Interfaces:**
- Produces: `@dataclass(frozen=True) class Pin` with `name`, `tag`, `registry_repo`, `manifest_digest`, `weights_digest`; `load_pin(name: str, path: Path = PINS_PATH) -> Pin` raising `ValueError` naming the field for a missing key, a non-string, or a digest not matching `sha256:[0-9a-f]{64}`; `blob_url(pin: Pin) -> str` per Global Constraints.

- [ ] **Step 1: Write failing tests** (`tests/test_scan_models.py`): `test_the_embed_pin_loads_with_both_digests`, `test_a_pin_with_a_malformed_digest_is_rejected`, `test_a_pin_missing_a_field_is_rejected`, `test_the_blob_url_is_built_from_the_repo_and_weights_digest`. In `tests/test_models_doc.py` replace the `DIGEST` constant: `test_the_embedding_model_and_its_digest_appear_in_the_model_inventory` reads both digests from `load_pin("embed")` and asserts the `embed` row contains the tag and both.
- [ ] **Step 2: Run** `uv run pytest tests/test_scan_models.py tests/test_models_doc.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the file, the dataclass and the two functions; the `embed` row of `MODELS.md` must already contain the weights digest (it holds the manifest digest and the `970aa74c…` text today: add the full weights digest to the "version or digest" cell).
- [ ] **Step 4: Run** the tests and `make lint test`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: pin the embedding weights in one file`, push.

### Task 2: Waivers for models

**Files:**
- Modify: `tools/audit.py`, `audit-ignores.yaml`, `tests/test_audit.py`

**Interfaces:**
- Consumes: the existing `load_ignores`.
- Produces: `load_ignores` returns `{"python": [...], "npm": [...], "models": [...]}` with the same reason and expiry rules for `models`; an absent `models` key is `[]`.

- [ ] **Step 1: Write failing tests:** `test_model_ignore_ids_are_returned_under_models`, `test_a_models_ignore_without_a_reason_is_rejected`, `test_an_expired_models_ignore_is_rejected`, `test_a_file_without_a_models_key_has_no_model_ignores`; update `test_ignore_ids_are_returned_per_ecosystem` for the extra `models: []` key.
- [ ] **Step 2: Run** `uv run pytest tests/test_audit.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** by extending the ecosystem loop; add `models: []` to `audit-ignores.yaml` with a one-line header comment on what an id is (a ModelAudit `rule_code`).
- [ ] **Step 4: Run** the tests and `make lint test`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: allow waiving a model scan finding`, push.

### Task 3: The checks, as pure functions

**Files:**
- Modify: `tools/scan_models.py`
- Test: `tests/test_scan_models.py`

**Interfaces:**
- Consumes: Task 1 `Pin`.
- Produces: `sha256_of(path: Path) -> str` (`sha256:<hex>`, streamed); `report_blocking(report: object, ignored: set[str]) -> list[str]` returning the unwaived `rule_code`s; `report_unusable(report: object) -> bool` true when the report is not a dict, lacks an `issues` list, or has `has_errors` or `incomplete_coverage` true; `parse_homelab_digest(text: str) -> str | None` (the digest after `EXPECTED_WEIGHTS_DIGEST`, `None` if absent or not `sha256:` plus 64 hex); `drift(pin: Pin, homelab_text: str) -> str | None` returning an error sentence naming both values, or `None` when equal.

- [ ] **Step 1: Write failing tests:** `test_sha256_of_a_file_matches_the_known_digest`, `test_a_critical_issue_blocks`, `test_a_warning_issue_blocks`, `test_an_info_or_debug_issue_does_not_block`, `test_success_true_does_not_hide_a_finding`, `test_a_waived_rule_code_does_not_block`, `test_an_unknown_severity_blocks`, `test_a_report_without_an_issues_list_is_unusable`, `test_a_report_with_errors_or_incomplete_coverage_is_unusable`, `test_the_homelab_digest_is_read_from_the_deployment_text`, `test_a_missing_or_malformed_homelab_digest_is_none`, `test_drift_is_none_when_the_digests_match`, `test_drift_names_both_values_when_they_differ`. Build reports inline in the shape above.
- [ ] **Step 2: Run** the file. Expected: FAIL.
- [ ] **Step 3: Implement** the five functions; a short comment on why `success` is not read.
- [ ] **Step 4: Run** the tests and `make lint test`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: add the model scan checks`, push.

### Task 4: The job: download, scan, drift, CI

**Files:**
- Modify: `tools/scan_models.py` (`main`), `tools/audit.py` (`--all-groups` on the export), `pyproject.toml`, `uv.lock`, `Makefile`, `.github/workflows/audit.yml`
- Test: `tests/test_scan_models.py` (the offline parts only)

**Interfaces:**
- Consumes: Tasks 1 to 3, `load_ignores(...)["models"]`.
- Produces: `main() -> int`: load ignores (a `ValueError` prints and returns 1); load the `embed` pin; fetch the homelab file and run `drift` (any failure returns 1); obtain the blob (a path given by `MODEL_BLOB_DIR` if a file named by the digest exists there, else download to it with the size cap, streaming, https only); recompute `sha256_of` and compare, mismatch returns 1 naming expected and actual; run `modelaudit scan <blob> --format json --output <tmp>` with the telemetry variables in `env`; exit 2 or anything but 0 and 1 returns 1; parse the report, `report_unusable` returns 1; `report_blocking` non-empty prints the rule codes and returns 1; otherwise print the pin, the ModelAudit version, the files and bytes scanned, and return 0. A `make scan-models` target runs it (`## ` help line, needs no node). `pyproject.toml` gains `scan = ["modelaudit==0.2.59"]` in `[dependency-groups]`; `uv.lock` updated and committed. `audit.yml` gains job `scan-models` (checkout, setup-uv at `0.13.10`, setup-python, `uv sync --group scan`, `actions/cache` of `MODEL_BLOB_DIR` keyed on `hashFiles('config/model-pins.yaml')`, then `make scan-models`), same triggers and permissions as the existing job; every new `uses:` pinned to a full commit SHA with its tag, verified with `gh api` (for an annotated tag resolve to the commit, not the tag object). `tools/audit.py`'s `uv export` gains `--all-groups`.

- [ ] **Step 1: Write failing tests** for the testable seams: `test_a_blob_with_the_wrong_digest_is_refused_before_scanning` (inject the scan runner as a parameter or monkeypatch `subprocess.run` and assert it is not called), `test_a_download_over_the_size_cap_is_refused`, `test_the_scan_runs_with_telemetry_disabled_in_its_environment` (capture `env` passed to `subprocess.run`), `test_exit_code_2_fails`, `test_a_missing_report_file_fails`. Fake `urllib.request.urlopen` and `subprocess.run`; no network.
- [ ] **Step 2: Run** the file. Expected: FAIL.
- [ ] **Step 3: Implement** `main` and its helpers; the other files as listed.
- [ ] **Step 4: Verify by hand and report the real output:** `uv sync --group scan` then `make scan-models` against the real blob (expect the clean result and the printed summary); `uv export --locked --no-emit-project --no-hashes --all-groups | grep -i modelaudit` shows it; then (a) a scratch copy of the pin with one digit of the weights digest changed fails on the hash check, (b) a scratch homelab text with a different digest fails the drift check, (c) a `bad.pkl` (pickle calling `os.system`) scanned through the same subprocess code path fails with `S201`, and with a valid waiver entry passes. `make lint test` passes.
- [ ] **Step 5: Commit** `feat: scan the pinned embedding weights in CI`, push. Open the job's first CI run and report its result before marking ready.

### Task 5: Docs and ADR

**Files:**
- Create: `docs/decisions/0019-model-weights-are-scanned-in-ci.md`
- Modify: `docs/decisions/README.md`, `MODELS.md`, `README.md`, `PLAN.md`, `tests/test_models_doc.py` (only if a column text check needs it)

**Interfaces:** none.

- [ ] **Step 1: Write ADR 0019** from `docs/decisions/template.md`: Accepted, 2026-12-08 or the merge date. Context: ADR 0015 said no model scanner; evidence from the spec (the real blob scans clean, the scanner reads header and metadata only, a pickle with `os.system` is caught, 83 packages and about 330 MB so a separate group). Decision: scan the pinned bytes in CI on pull requests and weekly with ModelAudit 0.2.59, telemetry opt-out set explicitly (the 0.2.32 PyPI page names the variables; the pinned 0.2.59's `--help` and runtime behaviour are what this repo verified), waivers in `audit-ignores.yaml`, the homelab digest compared with this repo's pin. Consequences: it amends 0015's "no scanner" and does not replace the format policy; it checks structure and metadata, not behaviour; a pin bump fails CI until the homelab change merges. ADR 0015 changes only its Status line to point here; add the index row.
- [ ] **Step 2: MODELS.md** `embed` "how verified": weights digest checked at pull in the homelab; ModelAudit `0.2.59` (structure and metadata) in CI on pull requests and weekly; the homelab's digest compared with `config/model-pins.yaml` in CI. **README.md** supply-chain section gets one sentence, true as merged, and `make scan-models` joins the Make list. **PLAN.md** step 7: GLiNER's safetensors are scanned at image build with the same pinned tool.
- [ ] **Step 3: Run** `make lint test`. Expected: PASS.
- [ ] **Step 4: Commit** `docs: record the model scan decision`, push; mark PR 34 ready only after the whole-branch review and a green `scan-models` job.

## Outside this plan

A homelab PR adds a comment beside `EXPECTED_WEIGHTS_DIGEST` naming `config/model-pins.yaml` here as its source. It changes no behaviour; it follows this PR's merge, under that repo's rules.
