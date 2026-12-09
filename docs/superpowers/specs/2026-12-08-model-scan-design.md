# Model scan in CI: design

A second layer on the supply-chain controls of ADR 0015: a static scan of the
pinned embedding weights, run in CI. It adds to the digest check and the
format policy; it replaces neither.

## Intent

ADR 0015 said "no model scanner" because safetensors-only and no remote code
leave nothing for ModelScan to inspect. The owner revisited it: ModelAudit
(promptfoo, MIT) scans GGUF and safetensors, so a scan is cheap to add and can
be described exactly. The aim is a CI job whose result a person can quote:
"the pinned bytes were fetched by digest and scanned by version X, clean, on
this date".

## Evidence

Run by hand 2026-12-08, scratch directory, `modelaudit==0.2.59` (PyPI latest,
MIT, Python `>=3.10,<3.16`), `PROMPTFOO_DISABLE_TELEMETRY=1`, `NO_ANALYTICS=1`:

- The weights blob `sha256:970aa74c0a90ef7482477cf803618e776e173c007bf957f635f1015bfcfef0e6`
  (274,290,656 bytes) downloads from
  `https://registry.ollama.ai/v2/library/nomic-embed-text/blobs/sha256:<hex>`
  without credentials, and its `sha256sum` equals the digest.
- `modelaudit scan nomic.gguf`: exit 0, "No security issues detected", scanner
  `gguf`, 4 checks passed, 2.96 s. Its summary reports "Size: 738.94 KB" for a
  274 MB file: it appears to read the GGUF header and metadata, not the tensor
  data. So the scan is a structural and metadata check, not proof the weights
  are benign.
- A pickle with an `os.system` reduce: exit 1, one CRITICAL finding. The tool
  exits non-zero on findings, so it can gate CI.
- `modelaudit` and its dependencies install as 83 packages and about 330 MB
  into a fresh venv, so it does not belong in the `dev` group.
- PyPI pages for 0.2.32 name the telemetry opt-outs; 0.2.26 does not. The
  opt-out is checked against the pinned version, not assumed.
- The pin lives in two places today: this repo's `MODELS.md` (the registry
  manifest digest `0a109f42…`, checked by `tests/test_models_doc.py`) and the
  homelab's `ollama-deployment.yaml` (`EXPECTED_WEIGHTS_DIGEST=sha256:970aa74c…`).
  The homelab repo is public.

## Goals

- A CI job, on every pull request and weekly, that fetches the pinned weights
  by digest, verifies the sha256, scans them with a pinned ModelAudit, and
  fails on any finding not waived in `audit-ignores.yaml` (reason and
  unexpired `expires`, as for the other audits).
- One source for the pin in this repo, read by the scan, the `MODELS.md` test
  and the drift check; the homelab references it.
- The homelab's `EXPECTED_WEIGHTS_DIGEST` and this repo's pin cannot drift
  silently.
- `MODELS.md` "how verified" for `embed` states exactly what runs: the digest
  check at pull (homelab) and ModelAudit `<version>` in CI on PRs and weekly.

## Non-goals and anti-goals

- No scan at pod start or in the init container: the pull-time digest check
  already proves the bytes are the ones scanned here.
- No scan of the app image, no SBOM, no signing (PLAN.md "Later").
- GLiNER's scan at image build belongs to PLAN step 7, when the model lands;
  this PR only records that it will use the same pinned tool.
- Anti-goal: describing the scan as a check of the weights' behaviour or
  content. Say "structure and metadata".
- Anti-goal: telemetry sent from CI; it is turned off explicitly, not left to
  the CI default.

## Approaches

- **Where it runs.** (a) Homelab init container: rejected (owner agreed), needs
  a second pinned image, repeats a check the digest already settles, and a
  false positive would crash-loop prod. (b) **Chosen:** CI, on the pinned bytes.
- **Where the tool lives.** (a) `dev` group: pulls 83 packages into every test
  job. (b) **Chosen (my call):** its own `scan` dependency group, hash-locked in
  `uv.lock`, installed only by the scan job; `make audit` must still cover that
  group's packages (`pip-audit` input includes it).
- **The pin.** (a) Keep digests in `MODELS.md` only and parse the table:
  fragile. (b) **Chosen (my call):** a small `config/model-pins.yaml` holding,
  for `embed`, the tag, the weights digest and the registry manifest digest;
  `MODELS.md` must show both digests and a test checks it; the scan reads the
  weights digest from it.
- **Drift check.** (a) Document only: the gap stays. (b) **Chosen (my call):**
  the CI job fetches the homelab's `ollama-deployment.yaml` from `main` (public
  repo) and compares `EXPECTED_WEIGHTS_DIGEST` with the pin; any difference
  fails. Cost: a pin bump here fails CI until the homelab change merges, which
  is the signal wanted. A failed fetch fails the job (closed), as in the other
  audits.
- **Download cost.** 274 MB per run. Cache the verified blob by digest with
  `actions/cache` so a pull request does not refetch it; the hash is checked on
  every run regardless, including a cache hit.

## Design

- `config/model-pins.yaml`, `tools/scan_models.py` (new, tested, no network in
  unit tests), a `make scan-models` target, a new `scan` group in
  `pyproject.toml` with `modelaudit==0.2.59` and its `uv.lock` update, a new
  job `scan-models` in `.github/workflows/audit.yml` (same triggers, SHA-pinned
  actions, `permissions: contents: read`, `UV_LOCKED`, uv `0.13.10`), and a new
  `models:` list in `audit-ignores.yaml`, loaded by the existing `load_ignores`.
- The script: read the pin; download the blob to a temp file with a size cap;
  verify sha256 (mismatch fails, naming expected and actual); run
  `modelaudit scan --format json` with `PROMPTFOO_DISABLE_TELEMETRY=1` and
  `NO_ANALYTICS=1` set in the subprocess environment; parse the report; a
  finding not waived fails; unparseable output, a non-zero exit with no
  parsable report, a download or fetch error all fail closed.
- `MODELS.md` `embed` row "how verified" becomes: weights digest checked at
  pull in the homelab; ModelAudit `0.2.59` (structure and metadata) in CI on
  pull requests and weekly; the homelab's digest compared with this pin in CI.
  The row says nothing until the job is merged and passing.
- ADR 0017 (numbering follows whichever ADR lands first; the number is the
  builder's) amends ADR 0015's "no model scanner": a static scan is added as a
  second layer, what it does and does not inspect, and the pinned version on
  which the telemetry opt-out was verified. ADR 0015 changes only its Status
  line, to point at the amendment.
- README's supply-chain section gains one sentence, true when merged.
- PLAN.md step 7: GLiNER's safetensors are scanned at image build with the
  same pinned tool.
- Homelab PR (separate repo, own spec there): a comment beside
  `EXPECTED_WEIGHTS_DIGEST` naming `config/model-pins.yaml` as the source. No
  behaviour change there.

## Constraints

- Only the CI scan job touches the network; unit tests use none.
- The Makefile owns the command; ignores need a reason and an unexpired ISO
  `expires`; subprocesses use argument lists, no shell.
- ModelAudit's version is pinned exactly and hash-locked; telemetry is
  disabled explicitly in the subprocess environment.
- Type hints and docstrings on every function; full-sentence test names; no
  plan references in code.

## Left to the builder

The cache key and size cap; how the JSON report's findings map to an ignore
id; the ADR number; the shape of `config/model-pins.yaml` beyond the three
values; whether the drift check lives in the same script.

## Tests

Unit, offline: the pin file loads and its weights digest appears in `MODELS.md`
(replacing the digest constant in `tests/test_models_doc.py`); a sha256
mismatch fails; a report with a finding fails and the same finding waived by an
unexpired ignore passes; an expired ignore fails; an unparsable report fails
closed; the drift comparison passes on equal digests, fails on unequal ones and
on a missing or unreadable homelab value. By hand, reported: the real job's
output on the real blob, and a deliberate mismatch (a wrong digest in a
scratch copy) failing.
