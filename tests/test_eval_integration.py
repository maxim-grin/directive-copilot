"""The evals' view of a real database: read-only, and what is stored in it."""

from datetime import date
from pathlib import Path

import pytest
from pdf_fixture import directive_pdf
from sqlalchemy import make_url, text
from sqlalchemy.exc import InternalError

from copilot.db import get_engine
from copilot.evals.preflight import Document, PreflightError, corpus, read_only_url
from copilot.ingest import ingest
from copilot.llm import FakeEmbedder
from copilot.migrate import migrate
from copilot.parse import NORMALIZER_VERSION

pytestmark = pytest.mark.integration


@pytest.fixture
def db(database: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv("EMBED_DIM", "768")
    migrate(database)
    ingest([directive_pdf(tmp_path / "d.pdf")], database, FakeEmbedder(768), "m1")
    return database


def test_the_eval_connection_cannot_write(db: str) -> None:
    engine = get_engine(read_only_url(db))
    insert = text("INSERT INTO questions (text) VALUES ('q')")
    try:
        with (
            pytest.raises(InternalError, match="read-only"),
            engine.begin() as connection,
        ):
            connection.execute(insert)
    finally:
        engine.dispose()
    # The same statement works otherwise, so it was the option that stopped it.
    with get_engine(db).begin() as connection:
        connection.execute(insert)


def test_corpus_reports_each_stored_directive(db: str) -> None:
    stored = corpus(db, "m1")
    assert stored.documents == {
        "099": Document(date(2030, 5, 4), NORMALIZER_VERSION, 2)
    }
    assert stored.sections[("099", "1.1")] == ["Trucks are weighed empty and full."]
    assert sorted(stored.sections) == [("099", "1"), ("099", "1.1")]


def test_chunks_of_another_embedding_model_stop_the_run(db: str) -> None:
    with pytest.raises(PreflightError, match="m2"):
        corpus(db, "m2")


def test_a_database_that_refuses_the_password_is_reported_without_it(db: str) -> None:
    url = make_url(db).set(password="wrong-pass-word")
    with pytest.raises(PreflightError) as caught:
        corpus(url.render_as_string(hide_password=False), "m1")
    assert "wrong-pass-word" not in str(caught.value)
