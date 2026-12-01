"""Refusals of the search command that need no database."""

import pytest

from copilot.search import main


@pytest.fixture(autouse=True)
def settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """A complete environment, so only the arguments can be what is refused."""
    # Nothing listens on port 1: no test here gets as far as a working database.
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@127.0.0.1:1/db")
    monkeypatch.setenv("LLM_PROVIDER", "fake")
    monkeypatch.setenv("EMBED_MODEL_NAME", "m1")


def test_blank_question_is_refused(caplog: pytest.LogCaptureFixture) -> None:
    assert main([" \n"]) != 0
    assert "question is blank" in caplog.text


def test_k_below_one_is_refused(caplog: pytest.LogCaptureFixture) -> None:
    assert main(["flaring", "--k", "0"]) != 0
    assert "--k" in caplog.text
