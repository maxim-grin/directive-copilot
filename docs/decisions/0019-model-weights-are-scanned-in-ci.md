# 0019: Model weights are scanned in CI

Status: Accepted
Date: 2026-12-08

## Context

ADR 0015 said "no model scanner": safetensors only and no remote code leave
nothing for ModelScan to inspect, and it kept a digest check (the homelab init
container verifies the weights blob sha256 at every start). The owner revisited
it: ModelAudit (promptfoo, MIT) scans GGUF and safetensors statically.

Measured 2026-12-08 with modelaudit 0.2.59:

- The pinned embedding weights
  `sha256:970aa74c0a90ef7482477cf803618e776e173c007bf957f635f1015bfcfef0e6`
  (274,290,656 bytes) download from the Ollama registry anonymously and hash
  to the pin.
- The scan exits 0 with no issues using the `gguf` scanner. Its report counts
  756,678 bytes scanned: the header and metadata, not the tensor data.
- A pickle calling `os.system` is caught (exit 1, rule code S201).
- The tool plus dependencies is 83 packages and about 330 MB, so it lives in
  its own `scan` dependency group, not `dev`.
- The report's `success` field is true even when issues exist, so the check
  never reads it.

## Decision

A `scan-models` job in the `Audit` workflow (every pull request and Mondays
06:00 UTC) fetches the weights by digest from the registry, recomputes the
sha256 every run (including on a cache hit; a bad cached copy is deleted and
fetched once more), and runs ModelAudit 0.2.59, pinned in the `scan` group and
hash-locked in `uv.lock`.

It fails on:

- a hash mismatch, or any fetch or download error;
- an unusable report (`has_errors` or `incomplete_coverage` missing or not
  False, or no issues list);
- an exit code other than 0 or 1, or exit 1 with nothing blocking;
- any issue whose severity is not `debug` or `info`, unless waived by its
  `rule_code` in the `models` list of `audit-ignores.yaml` (reason and
  unexpired expiry, as for the other audits).

The pin has one source, `config/model-pins.yaml`. `MODELS.md` must show both
digests (a test checks it). The job also fetches the homelab's
`ollama-deployment.yaml` from main and fails unless its
`EXPECTED_WEIGHTS_DIGEST` equals the pin, so the two cannot drift silently.
`make audit` now exports all dependency groups, so ModelAudit's own
dependencies are audited too.

Telemetry: the opt-out variables `PROMPTFOO_DISABLE_TELEMETRY=1` and
`NO_ANALYTICS=1` are forced in the scanner's environment. The PyPI page for
0.2.32 names them; this repo did not capture network traffic to prove nothing
is sent, and the pin is 0.2.59.

## Consequences

- This amends ADR 0015's "no model scanner". It does not replace the format
  policy or the digest check.
- The scan reads structure and metadata, not behaviour, so it is a second
  layer, not proof the weights are safe.
- GLiNER's safetensors will be scanned at image build with the same pinned
  tool when step 7 lands.
- A pin bump here fails CI until the homelab's digest is changed to match.
  That is the point.
- A vulnerability in a scan-only dependency turns `make audit` red, with
  `audit-ignores.yaml` as the valve.
- The drift check reads the homelab repo's main over the network.
- Revisit if the scanner's rule set changes the result on the same bytes; the
  a ModelAudit pin bump will show it.
