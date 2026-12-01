"""Refusals of the ingest command that need no database."""

from pathlib import Path

import pytest
from pdf_fixture import directive_pdf

from copilot.ingest import main
from copilot.llm import Embedder
from copilot.settings import Settings


@pytest.fixture(autouse=True)
def settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """A complete environment, so only what a test takes away can fail it."""
    # Nothing listens on port 1: no test here gets as far as a working database.
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@127.0.0.1:1/db")
    monkeypatch.setenv("LLM_PROVIDER", "fake")
    monkeypatch.setenv("EMBED_MODEL_NAME", "m1")


def test_main_names_database_url_when_unset(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.delenv("DATABASE_URL")
    assert main([str(directive_pdf(tmp_path / "good.pdf"))]) != 0
    assert "DATABASE_URL" in caplog.text


def test_main_names_embed_model_name_when_unset(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.delenv("EMBED_MODEL_NAME")
    assert main([str(directive_pdf(tmp_path / "good.pdf"))]) != 0
    assert "EMBED_MODEL_NAME" in caplog.text


def test_main_fails_when_there_are_no_pdfs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr("copilot.ingest.RAW_DIR", tmp_path)
    assert main([]) != 0
    assert str(tmp_path) in caplog.text


def test_main_fails_naming_a_missing_file(caplog: pytest.LogCaptureFixture) -> None:
    assert main(["nope.pdf"]) != 0
    assert "nope.pdf" in caplog.text


def test_main_keeps_a_malformed_database_url_out_of_the_log(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # An unescaped "@" in a password puts part of it where the port belongs.
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@x:s3cret/db")
    assert main([str(directive_pdf(tmp_path / "good.pdf"))]) != 0
    assert "ValueError" in caplog.text
    assert "s3cret" not in caplog.text


# A timeout discards the whole file's vectors, and a CPU embedder may be slow.
def test_main_gives_each_batch_ten_minutes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[float] = []

    def record(settings: Settings, timeout: float) -> Embedder:
        asked.append(timeout)
        raise ValueError("stop before any database work")

    monkeypatch.setattr("copilot.ingest.get_embedder", record)
    assert main([str(directive_pdf(tmp_path / "good.pdf"))]) != 0
    assert asked == [600]
