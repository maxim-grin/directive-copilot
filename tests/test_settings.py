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


def test_chat_settings_default_to_the_free_alias_and_60_asks_an_hour(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("CHAT_MODEL", "PROFILE", "ASKS_PER_HOUR"):
        monkeypatch.delenv(name, raising=False)
    settings = get_settings()
    assert settings.chat_model == "chat-dev"
    assert settings.profile == "local"
    assert settings.asks_per_hour == 60


def test_an_hourly_cap_of_zero_asks_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ASKS_PER_HOUR", "0")
    with pytest.raises(ValidationError):
        get_settings()


def test_judge_settings_default_to_the_llm_judge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("JUDGE", "JUDGE_MODEL", "CONFIDENCE_THRESHOLD"):
        monkeypatch.delenv(name, raising=False)
    s = get_settings()
    assert (s.judge, s.judge_model, s.confidence_threshold) == ("llm", "judge", 0.5)


def test_confidence_threshold_above_one_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CONFIDENCE_THRESHOLD", "1.5")
    with pytest.raises(ValidationError):
        get_settings()


def test_the_default_ttl_is_72_hours_and_zero_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("REVIEW_TTL_HOURS", raising=False)
    assert get_settings().review_ttl_hours == 72
    for bad in ("0", "-1", "soon"):
        monkeypatch.setenv("REVIEW_TTL_HOURS", bad)
        with pytest.raises(ValidationError):
            get_settings()
