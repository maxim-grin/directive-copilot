"""Building the pipeline's parts from settings, without the web layer."""

import subprocess
import sys
from collections.abc import Sequence
from datetime import date
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from copilot.search import Passage
from copilot.settings import Settings
from copilot.wiring import build_parts

PASSAGE = Passage(1, "060", date(2026, 3, 27), "2.3", "Notification", "text", 0.5)
URL = "postgresql+psycopg://u:p@127.0.0.1:1/db"


class RecordingEmbedder:
    def __init__(self) -> None:
        self.texts: list[str] = []

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.texts += texts
        return [[0.25] for _ in texts]


def settings(**changes: Any) -> Settings:
    values: dict[str, Any] = {
        "database_url": URL,
        "embed_model_name": "fake-embed",
        "embed_query_prefix": "search_query: ",
        "llm_provider": "fake",
        "judge": "fake",
    }
    return Settings(**values | changes)


def test_parts_search_with_the_query_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    embedder = RecordingEmbedder()
    searches: list[tuple[Any, ...]] = []

    def hybrid(*args: Any) -> list[Passage]:
        searches.append(args)
        return [PASSAGE]

    monkeypatch.setattr("copilot.wiring.get_embedder", lambda s: embedder)
    monkeypatch.setattr("copilot.wiring.hybrid", hybrid)
    parts = build_parts(settings())
    assert parts.retrieve("q") == [PASSAGE]
    assert parts.embed_query("other") == [0.25]
    assert embedder.texts == ["search_query: q", "search_query: other"]
    # The question itself goes to the keyword side without the prefix.
    assert searches == [(URL, "q", [0.25], "fake-embed")]


@pytest.mark.parametrize(
    ("missing", "variable"),
    [("database_url", "DATABASE_URL"), ("embed_model_name", "EMBED_MODEL_NAME")],
)
def test_a_missing_setting_is_named(missing: str, variable: str) -> None:
    with pytest.raises(ValueError, match=f"{variable} is not set"):
        build_parts(settings(**{missing: None}))


def test_given_prices_replace_the_file() -> None:
    assert build_parts(settings(), {}).prices == {}
    assert "chat" in build_parts(settings()).prices


def test_parts_make_a_pipeline_with_the_settings_threshold_and_profile() -> None:
    parts = build_parts(settings(confidence_threshold=0.9, profile="here"))
    pipeline = parts.pipeline(object(), InMemorySaver(), 7)  # type: ignore[arg-type]
    assert (pipeline._threshold, pipeline._profile, pipeline._per_hour) == (
        0.9,
        "here",
        7,
    )


def test_wiring_and_questions_import_without_fastapi() -> None:
    code = (
        "import sys, copilot.wiring, copilot.questions;"
        "sys.exit('fastapi' in sys.modules)"
    )
    subprocess.run([sys.executable, "-c", code], check=True)
