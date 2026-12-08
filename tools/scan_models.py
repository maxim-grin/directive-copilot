"""Scan pinned model weights: the pin file and its loader."""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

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
