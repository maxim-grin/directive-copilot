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


def test_auth_secret_under_32_characters_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUTH_SECRET", "x" * 31)
    with pytest.raises(ValidationError):
        get_settings()


def test_auth_secret_of_32_characters_is_accepted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUTH_SECRET", "x" * 32)
    secret = get_settings().auth_secret
    assert secret is not None
    assert secret.get_secret_value() == "x" * 32


def test_auth_secret_defaults_to_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTH_SECRET", raising=False)
    assert get_settings().auth_secret is None


def test_cookie_is_secure_unless_env_is_local(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENV", "local")
    assert get_settings().cookie_secure is False
    monkeypatch.setenv("ENV", "homelab")
    assert get_settings().cookie_secure is True
