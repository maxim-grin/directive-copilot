"""Scan pinned model weights: the pin file and its loader."""

import hashlib
import http.client
import importlib.metadata
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

import yaml

from tools.audit import IGNORES_PATH, load_ignores

PINS_PATH = Path(__file__).resolve().parent.parent / "config" / "model-pins.yaml"
DIGEST_RE = re.compile(r"sha256:[0-9a-f]{64}")
HOMELAB_DIGEST_RE = re.compile(
    r"^[ \t]*-[ \t]*name:[ \t]*EXPECTED_WEIGHTS_DIGEST[ \t]*\n"
    r"[ \t]*value:[ \t]*(sha256:[0-9a-f]{64})[ \t]*$",
    re.MULTILINE,
)
HOMELAB_NAME_RE = re.compile(
    r"^[ \t]*-[ \t]*name:[ \t]*EXPECTED_WEIGHTS_DIGEST\b", re.MULTILINE
)
HOMELAB_URL = (
    "https://raw.githubusercontent.com/maxim-grin/homelab/main/argocd/apps/"
    "directive-copilot/base/ollama-deployment.yaml"
)
SIZE_CAP = 400 * 1024 * 1024
SCAN_TIMEOUT = 600
NO_RULE_CODE = "<no rule code>"
REPO_RE = re.compile(r"[a-z0-9._-]+(/[a-z0-9._-]+)*")


@dataclass(frozen=True)
class Pin:
    """One pinned model: its registry tag, repo and both digests."""

    name: str
    tag: str
    registry_repo: str
    manifest_digest: str
    weights_digest: str


def load_pin(name: str, path: Path = PINS_PATH) -> Pin:
    """Return the named pin; raise ValueError naming the bad or missing field."""
    pins = yaml.safe_load(path.read_text())
    entry = pins.get(name) if isinstance(pins, dict) else None
    if not isinstance(entry, dict):
        raise ValueError(f"no pin named {name!r} in {path}")
    values: dict[str, str] = {}
    for field in ("tag", "registry_repo", "manifest_digest", "weights_digest"):
        value = entry.get(field)
        if not isinstance(value, str) or not value:
            raise ValueError(f"pin {name!r}: {field} must be a non-empty string")
        if field.endswith("_digest") and not DIGEST_RE.fullmatch(value):
            raise ValueError(f"pin {name!r}: {field} is not sha256:<64 hex>")
        if field == "registry_repo" and (
            not REPO_RE.fullmatch(value)
            or any(seg in (".", "..") for seg in value.split("/"))
        ):
            raise ValueError(f"pin {name!r}: {field} is not a plain repo path")
        values[field] = value
    return Pin(name=name, **values)


def blob_url(pin: Pin) -> str:
    """Return the registry URL of the pin's weights blob."""
    return (
        f"https://registry.ollama.ai/v2/{pin.registry_repo}/blobs/{pin.weights_digest}"
    )


def sha256_of(path: Path) -> str:
    """Return "sha256:<hex>" of the file, read in chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return f"sha256:{digest.hexdigest()}"


def report_blocking(report: object, ignored: set[str]) -> list[str]:
    """Return unwaived rule codes of blocking issues, de-duplicated in order.

    Anything whose severity is not exactly debug or info blocks, and an issue
    without a rule code (or a non-dict issue) blocks and cannot be waived.
    `success` is never read: ModelAudit sets it true even with findings.
    """
    issues = report.get("issues") if isinstance(report, dict) else None
    if not isinstance(issues, list):
        return [NO_RULE_CODE]
    blocking: dict[str, None] = {}
    for issue in issues:
        if isinstance(issue, dict) and issue.get("severity") in ("debug", "info"):
            continue
        code = issue.get("rule_code") if isinstance(issue, dict) else None
        if not isinstance(code, str) or not code:
            blocking[NO_RULE_CODE] = None
        elif code not in ignored:
            blocking[code] = None
    return list(blocking)


def report_unusable(report: object) -> bool:
    """Return True when the report cannot be trusted as a clean or failed scan."""
    if not isinstance(report, dict):
        return True
    issues = report.get("issues")
    if not isinstance(issues, list) or not all(isinstance(i, dict) for i in issues):
        return True
    scanned = report.get("files_scanned")
    # A scan that read nothing is not clean; bool is an int, so exclude it.
    if isinstance(scanned, bool) or not isinstance(scanned, int) or scanned < 1:
        return True
    # A renamed or dropped flag must fail loudly, so only an exact False passes.
    return any(
        report.get(k) is not False for k in ("has_errors", "incomplete_coverage")
    )


def parse_homelab_digest(text: str) -> str | None:
    """Return the single EXPECTED_WEIGHTS_DIGEST value, or None if not exactly one."""
    # Kubernetes applies the last duplicate env var, so any duplicate name line
    # (even a malformed one) refuses the file instead of letting first-wins pass.
    if len(HOMELAB_NAME_RE.findall(text)) != 1:
        return None
    match = HOMELAB_DIGEST_RE.search(text)
    return match.group(1) if match else None


def drift(pin: Pin, homelab_text: str) -> str | None:
    """Return an error sentence if the homelab digest differs from the pin."""
    found = parse_homelab_digest(homelab_text)
    if found == pin.weights_digest:
        return None
    if found is None:
        return (
            f"The homelab EXPECTED_WEIGHTS_DIGEST is missing or malformed; "
            f"the pin is {pin.weights_digest}."
        )
    return (
        f"The homelab EXPECTED_WEIGHTS_DIGEST is {found} but the pin is "
        f"{pin.weights_digest}."
    )


class _HttpsOnlyRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse any redirect whose target is not https (no downgrade to http)."""

    def redirect_request(  # type: ignore[no-untyped-def]  # urllib's own signature is untyped
        self, req, fp, code, msg, headers, newurl
    ):
        """Return the redirected request, or raise URLError for a non-https target."""
        if not newurl.lower().startswith("https://"):
            raise urllib.error.URLError(f"refusing redirect to non-https {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url: str) -> IO[bytes]:
    """Open an https URL with the https-only redirect policy; 60 s per read."""
    if not url.lower().startswith("https://"):
        raise ValueError(f"refusing non-https URL {url}")
    opener = urllib.request.build_opener(_HttpsOnlyRedirect)
    return opener.open(url, timeout=60)  # type: ignore[no-any-return]


def fetch_text(url: str) -> str:
    """Return the body of an https URL as text; raises on any failure."""
    with _open(url) as resp:
        return resp.read().decode("utf-8")


def download_blob(url: str, dest: Path, cap: int) -> None:
    """Stream an https URL into dest, refusing more than `cap` bytes.

    Writes to a temp file beside dest and renames only after the stream ends,
    so a failed or oversize download never leaves a file a later run would
    mistake for the blob. Raises ValueError (cap, non-https final URL).
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=dest.parent, prefix=".part-")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as out, _open(url) as resp:
            if not str(resp.url).lower().startswith("https://"):  # type: ignore[attr-defined]
                raise ValueError(f"final URL is not https: {resp.url}")  # type: ignore[attr-defined]
            length = resp.headers.get("Content-Length")  # type: ignore[attr-defined]
            if length is not None and int(length) > cap:
                raise ValueError(f"Content-Length {length} is over the {cap} byte cap")
            total = 0
            while chunk := resp.read(1 << 20):
                total += len(chunk)
                if total > cap:
                    raise ValueError(f"download is over the {cap} byte cap")
                out.write(chunk)
        tmp.replace(dest)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def run_modelaudit(blob: Path, report: Path) -> int:
    """Run ModelAudit on blob, writing JSON to report; return its exit code.

    The opt-outs are forced in the child's environment whatever the parent
    holds. No shell; the environment is never printed.
    """
    env = {**os.environ, "PROMPTFOO_DISABLE_TELEMETRY": "1", "NO_ANALYTICS": "1"}
    cmd = [
        sys.executable,
        "-m",
        "modelaudit",
        "scan",
        str(blob),
        "--format",
        "json",
        "--output",
        str(report),
    ]
    return subprocess.run(
        cmd, env=env, timeout=SCAN_TIMEOUT, check=False, capture_output=True
    ).returncode


def modelaudit_version() -> str:
    """Return the installed ModelAudit version (needs the scan group)."""
    return importlib.metadata.version("modelaudit")


def scan_blob(blob: Path, ignored: set[str]) -> tuple[int, str]:
    """Scan blob and judge the report; return (0, summary) or (1, reason)."""
    with tempfile.TemporaryDirectory() as tmp:
        report_path = Path(tmp) / "report.json"
        try:
            code = run_modelaudit(blob, report_path)
        except (OSError, subprocess.SubprocessError) as exc:
            return 1, f"ModelAudit did not run: {type(exc).__name__}"
        if code not in (0, 1):
            return 1, f"ModelAudit exited {code}."
        try:
            report: Any = json.loads(report_path.read_text())
        except (OSError, ValueError) as exc:
            return 1, f"No usable ModelAudit report: {type(exc).__name__}"
    if report_unusable(report):
        return (
            1,
            "The ModelAudit report is unusable (errors, partial coverage, no issues).",
        )
    blocking = report_blocking(report, ignored)
    waived = sum(
        1
        for i in report["issues"]
        if i.get("severity") not in ("debug", "info") and i.get("rule_code") in ignored
    )
    if code == 1 and not blocking and not waived:
        return 1, "ModelAudit exited 1 but its report shows no finding."
    if blocking:
        return 1, "Unwaived ModelAudit findings: " + ", ".join(blocking)
    version = modelaudit_version()
    return 0, (
        f"modelaudit {version}; files scanned: {report.get('files_scanned')}; "
        f"bytes scanned: {report.get('bytes_scanned')}; waived findings: {waived}"
    )


def main() -> int:
    """Check drift, fetch and hash the pinned weights, scan them; 0 only if clean.

    Environment: MODEL_BLOB_DIR is the blob cache (default: a fresh temp dir).
    """
    try:
        ignored = set(load_ignores(IGNORES_PATH)["models"])
        pin = load_pin("embed", PINS_PATH)
    except (ValueError, OSError, yaml.YAMLError) as exc:
        print(f"FAIL: {exc}")  # noqa: T201
        return 1
    try:
        homelab = fetch_text(HOMELAB_URL)
    except (OSError, ValueError, http.client.HTTPException) as exc:
        print(f"FAIL: could not fetch the homelab file: {type(exc).__name__}")  # noqa: T201
        return 1
    error = drift(pin, homelab)
    if error:
        print(f"FAIL: {error}")  # noqa: T201
        return 1
    with tempfile.TemporaryDirectory() as scratch:
        blob_dir = Path(os.environ.get("MODEL_BLOB_DIR") or scratch)
        blob = blob_dir / f"sha256-{pin.weights_digest.removeprefix('sha256:')}"
        actual = sha256_of(blob) if blob.is_file() else None
        if actual != pin.weights_digest:
            # A stale or poisoned cache copy is replaced once; only this local
            # file is ever deleted, and a still-wrong download is removed too.
            blob.unlink(missing_ok=True)
            try:
                download_blob(blob_url(pin), blob, SIZE_CAP)
            except (OSError, ValueError, http.client.HTTPException) as exc:
                print(f"FAIL: download failed: {exc}")  # noqa: T201
                return 1
            actual = sha256_of(blob)
            if actual != pin.weights_digest:
                blob.unlink(missing_ok=True)
                print(f"FAIL: blob digest {actual} != pinned {pin.weights_digest}.")  # noqa: T201
                return 1
        code, message = scan_blob(blob, ignored)
    if code:
        print(f"FAIL: {message}")  # noqa: T201
        return 1
    print(f"OK: {pin.name} {pin.tag} {pin.weights_digest}; {message}")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main())
