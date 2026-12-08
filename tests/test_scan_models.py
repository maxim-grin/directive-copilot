from pathlib import Path

import pytest

from tools.scan_models import Pin, blob_url, load_pin

MANIFEST = "sha256:0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f"
WEIGHTS = "sha256:970aa74c0a90ef7482477cf803618e776e173c007bf957f635f1015bfcfef0e6"


def _write(tmp_path: Path, body: str) -> Path:
    """Write a pins file and return its path."""
    path = tmp_path / "pins.yaml"
    path.write_text(body)
    return path


def _entry(**over: str) -> str:
    """Return a pins file body with one embed entry, fields overridable."""
    fields = {
        "tag": "nomic-embed-text:v1.5",
        "registry_repo": "library/nomic-embed-text",
        "manifest_digest": MANIFEST,
        "weights_digest": WEIGHTS,
    } | over
    return "embed:\n" + "".join(f"  {k}: {v}\n" for k, v in fields.items())


def test_the_embed_pin_loads_with_both_digests() -> None:
    """The checked-in pin file yields the embed pin."""
    pin = load_pin("embed")
    assert pin == Pin(
        "embed",
        "nomic-embed-text:v1.5",
        "library/nomic-embed-text",
        MANIFEST,
        WEIGHTS,
    )


def test_a_pin_with_a_malformed_digest_is_rejected(tmp_path: Path) -> None:
    """A digest that is not sha256 plus 64 lowercase hex names its field."""
    for bad in ("sha256:abc", WEIGHTS.upper().replace("SHA256", "sha256")):
        path = _write(tmp_path, _entry(weights_digest=bad))
        with pytest.raises(ValueError, match="weights_digest"):
            load_pin("embed", path)


def test_a_pin_missing_a_field_is_rejected(tmp_path: Path) -> None:
    """A missing key and a non-string value both name the field."""
    body = _entry().replace("  tag: nomic-embed-text:v1.5\n", "")
    with pytest.raises(ValueError, match="tag"):
        load_pin("embed", _write(tmp_path, body))
    with pytest.raises(ValueError, match="registry_repo"):
        load_pin("embed", _write(tmp_path, _entry(registry_repo="12")))


def test_the_blob_url_is_built_from_the_repo_and_weights_digest() -> None:
    """The URL is the registry blob path for the weights digest."""
    assert blob_url(load_pin("embed")) == (
        "https://registry.ollama.ai/v2/library/nomic-embed-text/blobs/" + WEIGHTS
    )
