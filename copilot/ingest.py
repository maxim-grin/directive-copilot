"""Store directive PDFs as embedded chunks, replacing older editions.

Run as ``python -m copilot.ingest [--force] [paths...]``.
"""

import argparse
import logging
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from sqlalchemy import Connection, Engine, text

from copilot.chunks import chunk_sections, tables_left
from copilot.db import error_summary, get_engine
from copilot.llm import Embedder, EmbeddingError, get_embedder
from copilot.parse import (
    NORMALIZER_VERSION,
    Directive,
    ParseError,
    file_sha256,
    parse_pdf,
)
from copilot.settings import get_settings

# Run as a script this module is ``__main__``, which names nothing in a log.
logger = logging.getLogger("copilot.ingest")

BATCH_SIZE = 16
# A CPU embedder's speed is unmeasured, and a timeout throws away the whole
# file's vectors; the Job's deadline already bounds a hang.
BATCH_TIMEOUT_S = 600.0
# Postgres advisory lock key; any number, as long as every run uses the same one.
LOCK_KEY = 60_017
RAW_DIR = Path(__file__).parents[1] / "data" / "raw"


class IngestError(Exception):
    """A setting, file or stored row that stops ingestion; the message says which."""


@dataclass(frozen=True)
class Outcome:
    """What happened to one file's directive."""

    directive: str
    status: Literal["ingested", "unchanged"]
    chunks: int  # rows now stored for the directive


def ingest(
    paths: Sequence[Path],
    database_url: str,
    embedder: Embedder,
    model_name: str,
    doc_prefix: str = "",
    force: bool = False,
) -> list[Outcome]:
    """Store each file's directive, in order, and return one outcome per file.

    A file already stored with chunks by this text normalizer is ``"unchanged"`` and
    an edition older than the stored one is refused, unless ``force``. Raises
    ``IngestError`` for a refusal, including chunks stored under a model other than
    ``model_name``; also raises ``ParseError``, ``EmbeddingError``, ``OSError`` and
    database errors. The file that fails changes nothing; those before it stay
    stored. Runs on one database replace one at a time, so a call waits while
    another is replacing.
    """
    engine = get_engine(database_url)
    with engine.connect() as connection:
        _check_model(connection, model_name)
    return [
        _ingest_file(engine, path, embedder, model_name, doc_prefix, force)
        for path in paths
    ]


def _check_model(connection: Connection, model_name: str) -> None:
    """Raise ``IngestError`` if any chunk is stored under another model."""
    stored = connection.scalars(text("SELECT DISTINCT embed_model FROM chunks"))
    # Vectors of two models are not comparable, so not even ``force`` mixes them.
    if others := sorted(set(stored) - {model_name}):
        raise IngestError(
            f"chunks are embedded with {', '.join(others)}, not {model_name}"
        )


def _check_edition(
    connection: Connection, name: str, directive: Directive, force: bool
) -> None:
    """Raise ``IngestError`` if the stored edition is newer, unless ``force``."""
    current = connection.scalar(
        text("SELECT edition_date FROM documents WHERE directive = :directive"),
        {"directive": directive.number},
    )
    if current and directive.edition_date < current and not force:
        raise IngestError(
            f"{name}: edition {directive.edition_date} of directive"
            f" {directive.number} is older than the stored {current};"
            " --force replaces it"
        )


def _ingest_file(
    engine: Engine,
    path: Path,
    embedder: Embedder,
    model_name: str,
    doc_prefix: str,
    force: bool,
) -> Outcome:
    """Do the work of ``ingest`` for one file and log what happened."""
    started = time.monotonic()
    with engine.connect() as connection:
        same = connection.execute(
            text(
                "SELECT d.directive, d.edition_date, count(c.id),"
                " d.normalizer_version FROM documents d"
                " LEFT JOIN chunks c ON c.document_id = d.id"
                " WHERE d.sha256 = :sha256 GROUP BY d.id"
            ),
            {"sha256": file_sha256(path)},
        ).one_or_none()
    # A document that lost its chunks is not stored: search would find nothing.
    if same and same[2] and not force:
        number, edition, count, version = same
        if version >= NORMALIZER_VERSION:
            logger.info(
                "directive %s unchanged: edition %s, %d chunks, %.1f s",
                number,
                edition,
                count,
                time.monotonic() - started,
            )
            return Outcome(number, "unchanged", count)
        logger.info("%s: stored by an older text normalizer", path.name)

    directive = parse_pdf(path)
    # Also checked before embedding, so a refusal costs no model calls.
    with engine.connect() as connection:
        _check_edition(connection, path.name, directive, force)
    for table in tables_left(directive.sections):
        logger.warning("directive %s: %s (left as it was)", directive.number, table)
    chunks = chunk_sections(directive.sections)
    # Storing none would delete the directive's chunks and report success.
    if not chunks:
        raise IngestError(f"{path.name}: no text to store")
    inputs = [
        f"{doc_prefix}Directive {directive.number}, section {chunk.section}"
        f" {chunk.heading}\n{chunk.text}"
        for chunk in chunks
    ]
    # Before the transaction: embedding takes long and may fail part way.
    batches = range(0, len(inputs), BATCH_SIZE)
    vectors: list[list[float]] = []
    for batch, start in enumerate(batches, 1):
        # Logged first, so a failed or hung request is named by the last line.
        logger.info("%s: embedding batch %d/%d", path.name, batch, len(batches))
        vectors += embedder.embed(inputs[start : start + BATCH_SIZE])
    # One transaction, so queries see the old edition or the new, never a part.
    with engine.begin() as connection:
        # Another run can commit while this one embeds, so only a check made while
        # no one else can replace keeps its newer edition or its model's chunks.
        connection.execute(
            text("SELECT pg_advisory_xact_lock(:key)"), {"key": LOCK_KEY}
        )
        _check_model(connection, model_name)
        _check_edition(connection, path.name, directive, force)
        connection.execute(
            text("DELETE FROM documents WHERE directive = :directive"),
            {"directive": directive.number},
        )
        document_id = connection.execute(
            text(
                "INSERT INTO documents"
                " (directive, title, edition_date, source_url, sha256,"
                " normalizer_version) VALUES (:directive, :title, :edition_date,"
                " :source_url, :sha256, :normalizer_version)"
                " RETURNING id"
            ),
            {
                "directive": directive.number,
                "title": directive.title,
                "edition_date": directive.edition_date,
                "source_url": directive.source_url,
                "sha256": directive.sha256,
                "normalizer_version": NORMALIZER_VERSION,
            },
        ).scalar_one()
        connection.execute(
            text(
                "INSERT INTO chunks"
                " (document_id, section, heading, text, embedding, embed_model)"
                " VALUES (:document_id, :section, :heading, :text,"
                " CAST(:embedding AS vector), :embed_model)"
            ),
            [
                {
                    "document_id": document_id,
                    "section": chunk.section,
                    "heading": chunk.heading,
                    "text": chunk.text,
                    "embedding": str(vector),
                    "embed_model": model_name,
                }
                for chunk, vector in zip(chunks, vectors, strict=True)
            ],
        )
    logger.info(
        "directive %s ingested: edition %s, %d sections, %d chunks, %.1f s",
        directive.number,
        directive.edition_date,
        len(directive.sections),
        len(chunks),
        time.monotonic() - started,
    )
    return Outcome(directive.number, "ingested", len(chunks))


def main(argv: Sequence[str] | None = None) -> int:
    """Ingest the files named in ``argv``, by default every PDF in ``RAW_DIR``.

    Return the exit status and log any failure; read settings from the environment.
    """
    parser = argparse.ArgumentParser(prog="python -m copilot.ingest")
    parser.add_argument(
        "--force",
        action="store_true",
        help="ingest unchanged files again and accept older editions",
    )
    parser.add_argument(
        "paths", nargs="*", type=Path, help=f"PDF files; default: all in {RAW_DIR}"
    )
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format="%(levelname)s %(name)s: %(message)s"
    )
    url = ""
    try:
        settings = get_settings()
        url = settings.database_url or ""
        if not url:
            raise IngestError("DATABASE_URL is not set")
        model_name = settings.embed_model_name
        if not model_name:
            raise IngestError("EMBED_MODEL_NAME is not set")
        paths = args.paths or sorted(RAW_DIR.glob("*.pdf"))
        if not paths:
            raise IngestError(f"no PDF files in {RAW_DIR}")
        if missing := [str(path) for path in paths if not path.is_file()]:
            raise IngestError(f"no such file: {', '.join(missing)}")
        embedder = get_embedder(settings, timeout=BATCH_TIMEOUT_S)
        try:
            get_engine(url)
        except ValueError as exc:
            # Its message quotes pieces of the URL, password included.
            summary = error_summary(url, exc)
            raise IngestError(f"DATABASE_URL is invalid: {summary}") from None
        ingest(
            paths,
            url,
            embedder,
            model_name,
            doc_prefix=settings.embed_doc_prefix,
            force=args.force,
        )
    except (ParseError, IngestError, EmbeddingError, ValueError) as exc:
        logger.error("ingest failed: %s", exc)
        return 1
    except Exception as exc:
        # No traceback: database errors can quote the URL, password included.
        logger.error("ingest failed: %s", error_summary(url, exc))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
