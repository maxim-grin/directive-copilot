"""Settings read from the environment."""

import pytest
from pydantic import ValidationError

from copilot.settings import get_settings


def test_embedding_prefixes_keep_their_trailing_space(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EMBED_DOC_PREFIX", "search_document: ")
    assert get_settings().embed_doc_prefix == "search_document: "


def test_embed_dim_defaults_to_768(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("EMBED_DIM", raising=False)
    assert get_settings().embed_dim == 768


def test_embed_dim_must_be_positive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EMBED_DIM", "0")
    with pytest.raises(ValidationError):
        get_settings()
