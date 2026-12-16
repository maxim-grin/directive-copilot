"""Builds the pipeline's parts from settings, for the app and the evals alike."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver

from copilot.graph import Pipeline, Retriever
from copilot.judges.base import Judge
from copilot.llm import get_chat_model, get_embedder, get_judge
from copilot.runs import PipelineRuns
from copilot.search import Passage, hybrid
from copilot.settings import Settings
from copilot.usage import Price, load_prices


@dataclass(frozen=True)
class Parts:
    """Everything a pipeline needs except where it keeps runs and state."""

    embed_query: Callable[[str], list[float]]
    retrieve: Retriever
    model: BaseChatModel
    judge: Judge
    prices: Mapping[str, Price]
    settings: Settings

    def pipeline(
        self, runs: PipelineRuns, saver: BaseCheckpointSaver[Any], per_hour: int
    ) -> Pipeline:
        """Return a pipeline storing in ``runs``, pausing in ``saver``."""
        return Pipeline(
            runs,
            self.retrieve,
            self.model,
            self.prices,
            self.settings.profile,
            per_hour,
            self.judge,
            self.settings.confidence_threshold,
            saver,
        )


def build_parts(settings: Settings, prices: Mapping[str, Price] | None = None) -> Parts:
    """Return the parts ``settings`` describe; ``ValueError`` names a missing one.

    ``prices`` of ``None`` means those in ``config/prices.yaml``.
    """
    url, model_name = settings.database_url, settings.embed_model_name
    if not url:
        raise ValueError("DATABASE_URL is not set")
    if not model_name:
        raise ValueError("EMBED_MODEL_NAME is not set")
    embedder = get_embedder(settings)

    def embed_query(question: str) -> list[float]:
        """Return ``question``'s vector, embedded as a search query."""
        [vector] = embedder.embed([settings.embed_query_prefix + question])
        return vector

    def retrieve(question: str) -> list[Passage]:
        """Return the passages closest to ``question``."""
        return hybrid(url, question, embed_query(question), model_name)

    if prices is None:
        prices = load_prices()
    return Parts(
        embed_query,
        retrieve,
        get_chat_model(settings),
        get_judge(settings, prices),
        prices,
        settings,
    )
