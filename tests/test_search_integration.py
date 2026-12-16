"""Searching generated directives in a database each test creates and drops."""

import math
import random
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
from copilot.search import hybrid, main, nearest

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


def unit(axis: int) -> list[float]:
    """A unit vector on one axis; vectors on different axes are 1 apart."""
    return [1.0 if i == axis else 0.0 for i in range(DIM)]


def store(
    url: str, heading: str, body: str, embedding: Sequence[float], model: str = "m1"
) -> int:
    """Store one chunk in directive 099 and return its id."""
    with get_engine(url).begin() as connection:
        document = connection.scalar(
            text(
                "INSERT INTO documents"
                " (directive, title, edition_date, source_url, sha256)"
                " VALUES ('099', 'Title', '2030-05-04', 'https://example.com/099', 'x')"
                " ON CONFLICT (directive) DO UPDATE SET title = EXCLUDED.title"
                " RETURNING id"
            )
        )
        return int(
            connection.scalar(
                text(
                    "INSERT INTO chunks"
                    " (document_id, section, heading, text, embedding, embed_model)"
                    " VALUES (:document, '1', :heading, :body,"
                    " CAST(:embedding AS vector), :model) RETURNING id"
                ),
                {
                    "document": document,
                    "heading": heading,
                    "body": body,
                    "embedding": str(list(embedding)),
                    "model": model,
                },
            )
        )


def test_hybrid_ranks_a_chunk_found_by_both_sides_first(empty: str) -> None:
    # Vector-only search ranks the unrelated chunk first.
    unrelated = store(empty, "Other", "Other words.", unit(0))
    both = store(empty, "Weigh", "Trucks are weighed.", [0.6, 0.8] + [0.0] * (DIM - 2))
    result = hybrid(empty, "weighed trucks", unit(0), "m1")
    assert [hit.chunk_id for hit in result] == [both, unrelated]


def test_a_keyword_only_match_is_returned_though_its_vector_is_far(empty: str) -> None:
    for _ in range(25):
        store(empty, "Other", "Unrelated words here.", unit(0))
    target = store(empty, "Maintenance", "Scales are calibrated yearly.", unit(1))
    # Only "scales" is shared with the question, so an AND query would miss it.
    result = hybrid(empty, "weighed trucks empty full scales", unit(0), "m1")
    assert target in [hit.chunk_id for hit in result]


def test_hybrid_ignores_chunks_of_another_embed_model(empty: str) -> None:
    other = store(empty, "Weigh", "Trucks are weighed.", unit(0), model="m2")
    own = store(empty, "Other", "Unrelated.", unit(1), model="m1")
    ids = [hit.chunk_id for hit in hybrid(empty, "weighed trucks", unit(0), "m1")]
    assert other not in ids
    assert ids == [own]


def test_a_question_of_only_stopwords_still_returns_vector_matches(empty: str) -> None:
    # Inserted far-first, so insertion order cannot pass for vector ranking.
    far = store(empty, "Other", "Something else.", unit(1))
    near = store(empty, "Other", "Anything at all.", unit(0))
    result = hybrid(empty, "what is it", unit(0), "m1")
    assert [hit.chunk_id for hit in result] == [near, far]


def test_hybrid_returns_at_most_k(empty: str) -> None:
    for axis in range(3):
        store(empty, "Other", "Unrelated.", unit(axis))
    assert len(hybrid(empty, "weighed trucks", unit(0), "m1", k=2)) == 2


def test_hybrid_returns_nothing_on_an_empty_table(empty: str) -> None:
    assert hybrid(empty, "weighed trucks", unit(0), "m1") == []


def keyword_order(url: str, question: str, stored: Sequence[int]) -> list[int]:
    """Return ``stored`` in result order; store them far away on ``unit(1)``.

    Vector search then finds only the caller's 20 or more chunks on ``unit(0)``,
    so nothing but the keyword side ranks the stored ones.
    """
    found = [hit.chunk_id for hit in hybrid(url, question, unit(0), "m1", k=100)]
    return [chunk for chunk in found if chunk in stored]


def test_a_rare_word_beats_a_long_chunk_repeating_common_ones(empty: str) -> None:
    for _ in range(20):
        store(empty, "Other", "Gas to the flare.", unit(0))
    long = store(empty, "Reports", "Gas goes to the flare. " * 100, unit(1))
    rare = store(empty, "Smoke", "An average of 40% opacity.", unit(1))
    question = "What opacity may gas from a flare have?"
    assert keyword_order(empty, question, [long, rare]) == [rare, long]


def test_of_two_chunks_with_the_word_once_the_shorter_ranks_first(empty: str) -> None:
    for _ in range(20):
        store(empty, "Other", "Unrelated.", unit(0))
    long = store(empty, "Smoke", "Opacity. " + "Something else. " * 100, unit(1))
    short = store(empty, "Smoke", "Opacity.", unit(1))
    assert keyword_order(empty, "opacity", [long, short]) == [short, long]


def test_a_word_is_as_rare_as_the_searched_models_chunks_make_it(empty: str) -> None:
    for _ in range(10):
        store(empty, "Other", "A pilot.", unit(0))
        store(empty, "Other", "Unrelated.", unit(0))
        store(empty, "Other", "Opacity.", unit(0), model="m2")
        store(empty, "Other", "Opacity.", unit(0), model="m2")
    common = store(empty, "Other", "One pilot.", unit(1))
    rare = store(empty, "Other", "One opacity.", unit(1))
    assert keyword_order(empty, "opacity pilot", [common, rare]) == [rare, common]


def test_keywords_rank_by_bm25_with_its_standard_constants(empty: str) -> None:
    rng = random.Random(7)
    terms = ["smoke", "pilot", "stack", "meter"]
    for _ in range(20):
        store(empty, "Notes", "Unrelated.", unit(0))
    bodies = {}
    for _ in range(15):
        words = rng.choices([*terms, "filler"], [1, 2, 4, 8, 20], k=rng.randint(3, 80))
        bodies[store(empty, "Notes", " ".join(words), unit(1))] = ["notes", *words]
    lengths = [len(words) for words in bodies.values()] + [2] * 20
    mean = sum(lengths) / len(lengths)

    def bm25(words: list[str]) -> float:
        score = 0.0
        for term in terms:
            holding = sum(term in other for other in bodies.values())
            rarity = math.log(1 + (len(lengths) - holding + 0.5) / (holding + 0.5))
            count = words.count(term)
            damping = 1.2 * (1 - 0.75 + 0.75 * len(words) / mean)
            score += rarity * count * (1.2 + 1) / (count + damping)
        return score

    expected = sorted(
        (chunk for chunk, words in bodies.items() if bm25(words)),
        key=lambda chunk: (-bm25(bodies[chunk]), chunk),
    )
    assert len(expected) > 10
    assert keyword_order(empty, " ".join(terms), list(bodies)) == expected
