"""Searching generated directives in a database each test creates and drops."""

from collections.abc import Sequence
from datetime import date
from pathlib import Path

import pytest
from pdf_fixture import directive_pdf
from sqlalchemy import text

from copilot.db import get_engine
from copilot.ingest import ingest
from copilot.llm import FakeEmbedder
from copilot.migrate import migrate
from copilot.search import main, nearest

pytestmark = pytest.mark.integration

# Wide enough that no two words of the fixture share a bucket by chance, which
# with a handful of buckets would decide the ranking.
DIM = 768
QUESTION = "weighed trucks empty full"


class Recorder(FakeEmbedder):
    """The fake embedder, keeping every text it was given."""

    def __init__(self) -> None:
        super().__init__(DIM)
        self.texts: list[str] = []

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.texts += texts
        return super().embed(texts)


@pytest.fixture
def empty(database: str, monkeypatch: pytest.MonkeyPatch) -> str:
    """A migrated database without chunks, and the settings to search it."""
    monkeypatch.setenv("EMBED_DIM", str(DIM))
    monkeypatch.setenv("LLM_PROVIDER", "fake")
    monkeypatch.setenv("EMBED_MODEL_NAME", "m1")
    migrate(database)
    return database


@pytest.fixture
def db(empty: str, tmp_path: Path) -> str:
    ingest([directive_pdf(tmp_path / "d.pdf")], empty, FakeEmbedder(DIM), "m1")
    return empty


def vector(question: str) -> list[float]:
    return FakeEmbedder(DIM).embed([question])[0]


def test_nearest_ranks_the_section_that_shares_words_first(db: str) -> None:
    hits = nearest(db, vector(QUESTION), 5, "m1")
    first = hits[0]
    assert (first.directive, first.edition_date, first.section, first.heading) == (
        "099",
        date(2030, 5, 4),
        "1.1",
        "Weigh scales",
    )
    assert first.text == "Trucks are weighed empty and full."
    assert [hit.section for hit in hits] == ["1.1", "1"]
    assert hits[0].distance < hits[1].distance


def test_nearest_returns_at_most_k(db: str) -> None:
    assert len(nearest(db, vector(QUESTION), 1, "m1")) == 1


def test_main_prints_rank_distance_directive_edition_section_and_heading(
    db: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    long_text = "Trucks are\nweighed. " + "x" * 300
    with get_engine(db).begin() as connection:
        connection.execute(
            text("UPDATE chunks SET text = :text WHERE section = '1.1'"),
            {"text": long_text},
        )
    embedder = Recorder()
    monkeypatch.setattr("copilot.search.get_embedder", lambda settings: embedder)
    monkeypatch.setenv("EMBED_QUERY_PREFIX", "q: ")
    assert main([QUESTION, "--k", "1"]) == 0
    assert embedder.texts == [f"q: {QUESTION}"]
    [hit] = nearest(db, vector(f"q: {QUESTION}"), 1, "m1")
    assert capsys.readouterr().out == (
        f"1. distance {hit.distance:.4f}, directive 099, edition 2030-05-04,"
        " section 1.1 Weigh scales\n"
        f"   Trucks are weighed. {'x' * 180}\n"
    )


def test_search_with_another_model_than_the_chunks_fails_saying_so(
    db: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("EMBED_MODEL_NAME", "m2")
    assert main([QUESTION]) != 0
    assert "chunks are embedded with m1, not m2" in caplog.text


def test_search_on_an_empty_table_fails(
    empty: str, caplog: pytest.LogCaptureFixture
) -> None:
    assert main([QUESTION]) != 0
    assert "no chunks" in caplog.text
