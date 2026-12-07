from pathlib import Path

import yaml

from copilot.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
DOC = (ROOT / "MODELS.md").read_text() if (ROOT / "MODELS.md").exists() else ""
DIGEST = "sha256:0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f"
COLUMNS = [
    "model",
    "purpose",
    "source",
    "version or digest",
    "format",
    "license",
    "where it runs",
    "where data goes",
    "how verified",
]


def test_every_price_key_appears_in_the_model_inventory() -> None:
    """A priced model without a row in MODELS.md fails."""
    keys = set(yaml.safe_load((ROOT / "config/prices.yaml").read_text())) - {"fake"}
    assert keys
    missing = {k for k in keys if f"`{k}`" not in DOC}
    assert not missing


def test_every_default_model_alias_appears_in_the_model_inventory() -> None:
    """Each default alias in Settings has a row in MODELS.md."""
    fields = Settings.model_fields
    aliases = {fields[n].default for n in ("chat_model", "judge_model", "embed_model")}
    missing = {a for a in aliases if f"`{a}`" not in DOC}
    assert not missing


def test_the_embedding_model_and_its_digest_appear_in_the_model_inventory() -> None:
    """The embedding model's tag and pinned digest are recorded."""
    assert "nomic-embed-text:v1.5" in DOC
    assert DIGEST in DOC


def test_the_inventory_has_every_required_column() -> None:
    """The table header names every required column, in order."""
    header = next((x for x in DOC.splitlines() if x.startswith("|")), "")
    cells = [c.strip().lower() for c in header.strip("|").split("|")]
    assert cells == COLUMNS
