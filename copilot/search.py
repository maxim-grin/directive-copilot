"""Rank stored chunks by how close they are to a question.

Run as ``python -m copilot.search "<question>" [--k 5]``.
"""

import argparse
import logging
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from sqlalchemy import text

from copilot.db import error_summary, get_engine
from copilot.llm import EmbeddingError, get_embedder
from copilot.settings import get_settings

# Run as a script this module is ``__main__``, which names nothing in a log.
logger = logging.getLogger("copilot.search")


class SearchError(Exception):
    """An argument, setting or empty result that stops a search; the message says so."""


@dataclass(frozen=True)
class Passage:
    """One stored chunk ranked by hybrid search; higher ``score`` is better."""

    chunk_id: int
    directive: str
    edition_date: date
    section: str
    heading: str
    text: str
    score: float


@dataclass(frozen=True)
class Hit:
    """One stored chunk and its cosine distance to the question; lower is closer."""

    chunk_id: int
    directive: str
    edition_date: date
    section: str
    heading: str
    text: str
    distance: float


def nearest(
    database_url: str, vector: Sequence[float], k: int, model_name: str
) -> list[Hit]:
    """Return up to ``k`` chunks embedded by ``model_name``, closest first.

    An empty list means no chunk is stored under that model. Raises database errors.
    """
    with get_engine(database_url).connect() as connection:
        found = connection.execute(
            text(
                "SELECT c.id AS chunk_id, d.directive, d.edition_date, c.section,"
                " c.heading, c.text,"
                " c.embedding <=> CAST(:query AS vector) AS distance"
                " FROM chunks c JOIN documents d ON d.id = c.document_id"
                " WHERE c.embed_model = :model"
                " ORDER BY c.embedding <=> CAST(:query AS vector) LIMIT :k"
            ),
            {"query": str(list(vector)), "model": model_name, "k": k},
        )
        return [Hit(**row) for row in found.mappings()]


# Reciprocal rank fusion's constant; the usual value from the original paper.
RRF_K = 60
# How many chunks each side contributes to the fusion.
SIDE_LIMIT = 20
# BM25's usual constants: how soon repeating a word stops counting, and how much a
# long chunk is marked down. Tuning them on the eval questions would make the
# scores meaningless.
BM25_K1 = 1.2
BM25_B = 0.75


def hybrid(
    database_url: str,
    question: str,
    vector: Sequence[float],
    model_name: str,
    k: int = 10,
) -> list[Passage]:
    """Return up to ``k`` chunks ranked by reciprocal rank fusion of both searches.

    Only chunks embedded by ``model_name`` are considered. The keyword side is BM25:
    one shared word is enough to match, and rare words count for more than common
    ones, which Postgres's own ranking ignores. A question with only stopwords has
    no keyword match and ranks by vector alone. Raises database errors.
    """
    with get_engine(database_url).connect() as connection:
        found = connection.execute(
            text(
                "WITH vector_side AS (SELECT c.id,"
                " row_number() OVER (ORDER BY c.embedding <=> CAST(:query AS vector),"
                " c.id) AS rank FROM chunks c WHERE c.embed_model = :model"
                " ORDER BY c.embedding <=> CAST(:query AS vector), c.id LIMIT :side),"
                " words AS (SELECT c.id, w.lexeme,"
                " CAST(cardinality(w.positions) AS float8) AS uses"
                " FROM chunks c, unnest(c.tsv) AS w WHERE c.embed_model = :model),"
                " lengths AS (SELECT id, sum(uses) AS length FROM words GROUP BY id),"
                " corpus AS (SELECT CAST(count(*) AS float8) AS chunks,"
                " avg(length) AS mean_length FROM lengths),"
                " asked AS (SELECT unnest(tsvector_to_array("
                "to_tsvector('english', :question))) AS lexeme),"
                " rarity AS (SELECT lexeme,"
                " ln(1 + (chunks - count(*) + 0.5) / (count(*) + 0.5)) AS weight"
                " FROM words JOIN asked USING (lexeme) CROSS JOIN corpus"
                " GROUP BY lexeme, chunks),"
                " bm25 AS (SELECT id, sum(weight * uses * (:k1 + 1)"
                " / (uses + :k1 * (1 - :b + :b * length / mean_length))) AS score"
                " FROM words JOIN rarity USING (lexeme) JOIN lengths USING (id)"
                " CROSS JOIN corpus GROUP BY id),"
                " keyword_side AS (SELECT id,"
                " row_number() OVER (ORDER BY score DESC, id) AS rank"
                " FROM bm25 ORDER BY score DESC, id LIMIT :side),"
                " fused AS (SELECT sides.id,"
                " CAST(sum(1.0 / (:rrf + sides.rank)) AS float8) AS score"
                " FROM (SELECT id, rank FROM vector_side"
                " UNION ALL SELECT id, rank FROM keyword_side) AS sides"
                " GROUP BY sides.id)"
                " SELECT c.id AS chunk_id, d.directive, d.edition_date, c.section,"
                " c.heading, c.text, fused.score"
                " FROM fused JOIN chunks c ON c.id = fused.id"
                " JOIN documents d ON d.id = c.document_id"
                " ORDER BY fused.score DESC, c.id LIMIT :k"
            ),
            {
                "question": question,
                "query": str(list(vector)),
                "model": model_name,
                "side": SIDE_LIMIT,
                "rrf": RRF_K,
                "k1": BM25_K1,
                "b": BM25_B,
                "k": k,
            },
        )
        return [Passage(**row) for row in found.mappings()]


def _why_empty(database_url: str, model_name: str) -> str:
    """Say why no chunk is stored under ``model_name``."""
    with get_engine(database_url).connect() as connection:
        stored = sorted(
            connection.scalars(text("SELECT DISTINCT embed_model FROM chunks"))
        )
    if not stored:
        return "no chunks are stored; run python -m copilot.ingest first"
    return f"chunks are embedded with {', '.join(stored)}, not {model_name}"


def main(argv: Sequence[str] | None = None) -> int:
    """Print the chunks closest to the question in ``argv``.

    Return the exit status, non-zero also when nothing is found, and log any
    failure; read settings from the environment.
    """
    parser = argparse.ArgumentParser(prog="python -m copilot.search")
    parser.add_argument("question")
    parser.add_argument("--k", type=int, default=5, help="chunks to print; default: 5")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format="%(levelname)s %(name)s: %(message)s"
    )
    url = ""
    try:
        if not args.question.strip():
            raise SearchError("the question is blank")
        if args.k < 1:
            raise SearchError("--k must be at least 1")
        settings = get_settings()
        url = settings.database_url or ""
        if not url:
            raise SearchError("DATABASE_URL is not set")
        model_name = settings.embed_model_name
        if not model_name:
            raise SearchError("EMBED_MODEL_NAME is not set")
        embedder = get_embedder(settings)
        try:
            get_engine(url)
        except ValueError as exc:
            # Its message quotes pieces of the URL, password included.
            summary = error_summary(url, exc)
            raise SearchError(f"DATABASE_URL is invalid: {summary}") from None
        [vector] = embedder.embed([settings.embed_query_prefix + args.question])
        hits = nearest(url, vector, args.k, model_name)
        if not hits:
            raise SearchError(_why_empty(url, model_name))
        for rank, hit in enumerate(hits, 1):
            sys.stdout.write(
                f"{rank}. distance {hit.distance:.4f}, directive {hit.directive},"
                f" edition {hit.edition_date}, section {hit.section} {hit.heading}\n"
                f"   {' '.join(hit.text[:200].split())}\n"
            )
    except (SearchError, EmbeddingError, ValueError) as exc:
        logger.error("search failed: %s", exc)
        return 1
    except Exception as exc:
        # No traceback: database errors can quote the URL, password included.
        logger.error("search failed: %s", error_summary(url, exc))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
