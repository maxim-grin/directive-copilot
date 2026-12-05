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


def hybrid(
    database_url: str,
    question: str,
    vector: Sequence[float],
    model_name: str,
    k: int = 6,
) -> list[Passage]:
    """Return up to ``k`` chunks ranked by reciprocal rank fusion of both searches.

    Only chunks embedded by ``model_name`` are considered. Keyword terms are OR-ed:
    AND-ing a whole question matches almost no chunk. A question with only stopwords
    has no keyword match and ranks by vector alone. Raises database errors.
    """
    with get_engine(database_url).connect() as connection:
        found = connection.execute(
            text(
                "WITH q AS (SELECT replace(plainto_tsquery('english', :question)::text,"
                " '&', '|')::tsquery AS query),"
                " vector_side AS (SELECT c.id,"
                " row_number() OVER (ORDER BY c.embedding <=> CAST(:query AS vector),"
                " c.id) AS rank FROM chunks c WHERE c.embed_model = :model"
                " ORDER BY c.embedding <=> CAST(:query AS vector), c.id LIMIT :side),"
                " keyword_side AS (SELECT c.id,"
                " row_number() OVER (ORDER BY ts_rank_cd(c.tsv, q.query) DESC, c.id)"
                " AS rank FROM chunks c, q"
                " WHERE c.embed_model = :model AND c.tsv @@ q.query"
                " ORDER BY ts_rank_cd(c.tsv, q.query) DESC, c.id LIMIT :side),"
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
