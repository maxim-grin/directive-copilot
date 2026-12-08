"""Scan pinned model weights: the pin file and its loader."""

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

PINS_PATH = Path(__file__).resolve().parent.parent / "config" / "model-pins.yaml"
DIGEST_RE = re.compile(r"sha256:[0-9a-f]{64}")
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
