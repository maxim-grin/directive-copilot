"""Ingesting generated directives into a database each test creates and drops."""

import logging
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest
from conftest import rows
from pdf_fixture import Text, directive_pdf, write_pdf
from sqlalchemy import make_url, text
from sqlalchemy.exc import DBAPIError

from copilot.db import get_engine
from copilot.ingest import LOCK_KEY, IngestError, Outcome, ingest, main
from copilot.llm import EmbeddingError, FakeEmbedder
from copilot.migrate import migrate
from copilot.parse import NORMALIZER_VERSION, ParseError

pytestmark = pytest.mark.integration

NEW_BODY = (("1", "Introduction", "Venting is limited at every site."),)


class Recorder(FakeEmbedder):
    """The fake embedder, keeping the texts of each call."""

    def __init__(self) -> None:
        super().__init__(8)
        self.calls: list[list[str]] = []

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return super().embed(texts)


class Broken(FakeEmbedder):
    """An embedder whose gateway is down."""

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        raise EmbeddingError("gateway down")


class Meanwhile(FakeEmbedder):
    """An embedder during whose work something else happens to the database."""

    def __init__(self, happens: Callable[[], object]) -> None:
        super().__init__(8)
        self.happens = happens

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.happens()
        return super().embed(texts)


@pytest.fixture
def db(database: str, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv("EMBED_DIM", "8")
    migrate(database)
    return database


@pytest.fixture
def old(tmp_path: Path) -> Path:
    return directive_pdf(tmp_path / "old.pdf")


@pytest.fixture
def new(tmp_path: Path) -> Path:
    return directive_pdf(
        tmp_path / "new.pdf", released="June 1, 2031", sections=NEW_BODY
    )


def run(
    url: str, *paths: Path, model: str = "m1", force: bool = False
) -> list[Outcome]:
    return ingest(paths, url, FakeEmbedder(8), model, force=force)


def query(url: str, statement: str) -> list[str]:
    with get_engine(url).connect() as connection:
        return rows(connection, statement)


def stored(url: str) -> list[tuple[object, ...]]:
    """Return every chunk with its document, ids included."""
    statement = text(
        "SELECT d.id, d.directive, d.edition_date, d.sha256, c.id, c.text,"
        " c.embed_model FROM documents d JOIN chunks c ON c.document_id = d.id"
        " ORDER BY c.id"
    )
    with get_engine(url).connect() as connection:
        return [tuple(row) for row in connection.execute(statement)]


def test_first_run_stores_the_directive_and_its_chunks(db: str, old: Path) -> None:
    assert run(db, old) == [Outcome("099", "ingested", 2)]
    assert query(
        db,
        "SELECT concat_ws('|', directive, title, edition_date, source_url,"
        " length(sha256)) FROM documents",
    ) == [
        "099|Test Directive|2030-05-04|"
        "https://static.aer.ca/prd/documents/directives/Directive099.pdf|64"
    ]
    assert query(
        db,
        "SELECT concat_ws('|', section, heading, embed_model, tsv <> ''::tsvector)"
        " FROM chunks ORDER BY id",
    ) == ["1|Introduction|m1|t", "1.1|Weigh scales|m1|t"]


def test_stored_text_is_body_and_embedded_text_carries_prefix_and_heading(
    db: str, old: Path
) -> None:
    embedder = Recorder()
    ingest([old], db, embedder, "m1", doc_prefix="p: ")
    assert embedder.calls[0][0] == (
        "p: Directive 099, section 1 Introduction\nFlare stacks must meet noise limits."
    )
    assert query(db, "SELECT text FROM chunks WHERE section = '1'") == [
        "Flare stacks must meet noise limits."
    ]


def test_chunks_are_embedded_in_batches_and_each_keeps_its_own_vector(
    db: str, old: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("copilot.ingest.BATCH_SIZE", 1)
    embedder = Recorder()
    ingest([old], db, embedder, "m1")
    assert [len(call) for call in embedder.calls] == [1, 1]
    with get_engine(db).connect() as connection:
        for [sent] in embedder.calls:
            nearest = connection.execute(
                text(
                    "SELECT text FROM chunks"
                    " ORDER BY embedding <=> CAST(:vector AS vector) LIMIT 1"
                ),
                {"vector": str(FakeEmbedder(8).embed([sent])[0])},
            ).scalar_one()
            assert sent.endswith(f"\n{nearest}")


def test_each_batch_is_logged_before_it_is_embedded(
    db: str,
    old: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # The last line then names the file and batch that failed or hangs.
    monkeypatch.setattr("copilot.ingest.BATCH_SIZE", 1)
    caplog.set_level(logging.INFO, logger="copilot.ingest")
    seen: list[str] = []
    ingest([old], db, Meanwhile(lambda: seen.append(caplog.messages[-1])), "m1")
    assert seen == ["old.pdf: embedding batch 1/2", "old.pdf: embedding batch 2/2"]


def test_second_run_changes_nothing(db: str, old: Path) -> None:
    run(db, old)
    before = stored(db)
    embedder = Recorder()
    assert ingest([old], db, embedder, "m1") == [Outcome("099", "unchanged", 2)]
    assert stored(db) == before
    assert embedder.calls == []


def test_an_unchanged_file_without_stored_chunks_is_ingested_again(
    db: str, old: Path
) -> None:
    # Skipping it reported success while search said to run ingest.
    run(db, old)
    with get_engine(db).begin() as connection:
        connection.execute(text("DELETE FROM chunks"))
    assert run(db, old) == [Outcome("099", "ingested", 2)]
    assert query(db, "SELECT count(*) FROM chunks") == ["2"]


def test_a_document_from_an_older_normalizer_is_ingested_again_once(
    db: str, old: Path
) -> None:
    run(db, old)
    with get_engine(db).begin() as connection:
        connection.execute(text("UPDATE documents SET normalizer_version = 0"))
    assert run(db, old) == [Outcome("099", "ingested", 2)]
    assert query(db, "SELECT normalizer_version FROM documents") == [
        str(NORMALIZER_VERSION)
    ]
    assert run(db, old) == [Outcome("099", "unchanged", 2)]


def test_a_document_stored_before_tables_were_kept_whole_is_ingested_again(
    db: str, old: Path
) -> None:
    run(db, old)
    with get_engine(db).begin() as connection:
        connection.execute(text("UPDATE documents SET normalizer_version = 1"))

    [outcome] = run(db, old)

    assert outcome.status == "ingested"


def test_ingest_warns_about_each_table_it_leaves(
    db: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    page = [
        Text(99, 100, "1", "Arial"),
        Text(135, 100, "Introduction", "Arial"),
        Text(99, 130, "Table 4. No lines", "Arial-Bold", 9),
        Text(99, 160, "Some cell", "Arial", 9),
    ]
    path = write_pdf(
        tmp_path / "unclear.pdf",
        [[Text(72, 100, "Release date: May 4, 2030")], page],
        "Directive 099: Test Directive",
        [("1 Introduction", 1)],
    )

    [outcome] = run(db, path)

    assert outcome.status == "ingested"
    assert [r.getMessage() for r in caplog.records if r.levelname == "WARNING"] == [
        "directive 099: table 4 in section 1: no line under its caption"
        " (left as it was)"
    ]


def test_force_ingests_an_unchanged_file_again(db: str, old: Path) -> None:
    run(db, old)
    before = {row[4] for row in stored(db)}
    assert run(db, old, force=True) == [Outcome("099", "ingested", 2)]
    after = {row[4] for row in stored(db)}
    assert len(after) == 2
    assert before.isdisjoint(after)


def test_a_new_edition_replaces_the_old_chunks(db: str, old: Path, new: Path) -> None:
    run(db, old)
    assert run(db, new) == [Outcome("099", "ingested", 1)]
    assert query(db, "SELECT edition_date FROM documents") == ["2031-06-01"]
    assert query(db, "SELECT text FROM chunks") == [NEW_BODY[0][2]]


def test_an_older_edition_is_refused_unless_forced(
    db: str, old: Path, new: Path
) -> None:
    run(db, new)
    before = stored(db)
    with pytest.raises(IngestError, match="2030-05-04.*2031-06-01"):
        run(db, old)
    assert stored(db) == before
    assert run(db, old, force=True) == [Outcome("099", "ingested", 2)]
    assert query(db, "SELECT edition_date FROM documents") == ["2030-05-04"]


def test_a_second_embedding_model_is_refused_even_with_force(
    db: str, old: Path, new: Path
) -> None:
    run(db, old)
    before = stored(db)
    embedder = Recorder()
    with pytest.raises(IngestError, match="m1"):
        ingest([new], db, embedder, "m2", force=True)
    assert embedder.calls == []
    assert stored(db) == before


def test_a_file_without_any_text_is_refused(db: str, old: Path, tmp_path: Path) -> None:
    run(db, old)
    before = stored(db)
    empty = directive_pdf(
        tmp_path / "empty.pdf",
        released="June 1, 2031",
        sections=(("1", "Introduction", ""),),
    )
    with pytest.raises(IngestError, match="empty.pdf"):
        run(db, empty)
    assert stored(db) == before


def test_embedding_failure_leaves_the_old_rows(db: str, old: Path, new: Path) -> None:
    run(db, old)
    before = stored(db)
    with pytest.raises(EmbeddingError):
        ingest([new], db, Broken(8), "m1")
    assert stored(db) == before


def test_failed_insert_leaves_the_old_rows(db: str, old: Path, new: Path) -> None:
    run(db, old)
    before = stored(db)
    with pytest.raises(DBAPIError, match="dimensions"):
        ingest([new], db, FakeEmbedder(7), "m1")
    assert stored(db) == before


def test_directives_done_before_a_failure_stay(
    db: str, old: Path, tmp_path: Path
) -> None:
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"not a PDF")
    with pytest.raises(ParseError, match="broken.pdf"):
        run(db, old, broken)
    assert query(db, "SELECT directive FROM documents") == ["099"]
    assert query(db, "SELECT count(*) FROM chunks") == ["2"]


def test_two_editions_in_one_run_keep_the_newer(db: str, old: Path, new: Path) -> None:
    with pytest.raises(IngestError):
        run(db, new, old)
    assert query(db, "SELECT edition_date FROM documents") == ["2031-06-01"]
    assert query(db, "SELECT text FROM chunks") == [NEW_BODY[0][2]]


def test_another_models_chunks_stored_while_embedding_refuse_the_run(
    db: str, old: Path, tmp_path: Path
) -> None:
    other = directive_pdf(tmp_path / "other.pdf", number="098")
    theirs: list[tuple[object, ...]] = []

    def other_run() -> None:
        run(db, other, model="m2")
        theirs.extend(stored(db))

    with pytest.raises(IngestError, match="m2"):
        ingest([old], db, Meanwhile(other_run), "m1", force=True)
    assert len(theirs) == 2
    assert stored(db) == theirs


def test_a_newer_edition_stored_while_embedding_refuses_the_older_one(
    db: str, old: Path, new: Path
) -> None:
    theirs: list[tuple[object, ...]] = []

    def other_run() -> None:
        run(db, new)
        theirs.extend(stored(db))

    with pytest.raises(IngestError, match="2030-05-04.*2031-06-01"):
        ingest([old], db, Meanwhile(other_run), "m1")
    assert len(theirs) == 1
    assert stored(db) == theirs


def test_force_replaces_a_newer_edition_stored_while_embedding(
    db: str, old: Path, new: Path
) -> None:
    embedder = Meanwhile(lambda: run(db, new))
    assert ingest([old], db, embedder, "m1", force=True) == [
        Outcome("099", "ingested", 2)
    ]
    assert query(db, "SELECT edition_date FROM documents") == ["2030-05-04"]


def test_a_run_waits_while_another_holds_the_replace_lock(db: str, old: Path) -> None:
    waiting = (
        "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted"
        " AND database = (SELECT oid FROM pg_database"
        " WHERE datname = current_database())"
    )
    with ThreadPoolExecutor() as pool:
        # Closed before the pool, so a failed assert cannot leave the run waiting.
        with get_engine(db).connect() as holder:
            holder.execute(
                text("SELECT pg_advisory_xact_lock(:key)"), {"key": LOCK_KEY}
            )
            result = pool.submit(run, db, old)
            give_up = time.monotonic() + 10
            while query(db, waiting) == ["0"] and not result.done():
                assert time.monotonic() < give_up
                time.sleep(0.05)
            assert query(db, waiting) == ["1"]
            assert not result.done()
            assert query(db, "SELECT count(*) FROM documents") == ["0"]
        assert result.result(timeout=10) == [Outcome("099", "ingested", 2)]


def test_main_exits_zero_and_reports_each_directive(
    db: str,
    old: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "fake")
    monkeypatch.setenv("EMBED_MODEL_NAME", "m1")
    caplog.set_level(logging.INFO)
    for status in ("ingested", "unchanged"):
        caplog.clear()
        assert main([str(old)]) == 0
        [line] = [m for m in caplog.messages if status in m]
        assert "099" in line
        assert "2030-05-04" in line
        assert "2 chunks" in line
    caplog.clear()
    assert main(["--force", str(old)]) == 0
    assert "ingested" in caplog.text
    password = uuid4().hex
    wrong = make_url(db).set(password=password)
    monkeypatch.setenv("DATABASE_URL", wrong.render_as_string(hide_password=False))
    caplog.clear()
    assert main([str(old)]) != 0
    assert "password authentication failed" in caplog.text
    assert password not in caplog.text
    assert "Traceback" not in caplog.text
    assert not [record for record in caplog.records if record.exc_info]
