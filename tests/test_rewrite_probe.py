"""``python -m copilot.evals.rewrite_probe``: parsing, merging, dry run and a run."""

import re
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest

from copilot.evals import rewrite_probe as probe
from copilot.evals.__main__ import CASES
from copilot.evals.cases import load_cases
from copilot.llm import FakeEmbedder
from copilot.search import Hit, Passage
from copilot.settings import Settings


def _passage(chunk_id: int, section: str, text: str = "x") -> Passage:
    """Return a chunk of directive 060."""
    return Passage(chunk_id, "060", date(2024, 1, 1), section, "h", text, 0.0)


def test_rewrites_lose_bullets_and_numbers_and_stop_at_two() -> None:
    reply = "1. notify residents\n\n- flare permit\nthird line"
    assert probe.parse_rewrites(reply) == ("notify residents", "flare permit")


def test_a_long_rewrite_is_cut_at_a_fixed_length() -> None:
    [query] = probe.parse_rewrites("x" * 1000)
    assert len(query) == probe.MAX_QUERY_CHARS


def test_a_section_both_lists_rank_low_beats_one_only_one_ranks_first() -> None:
    assert probe.fuse([[1, 9], [7, 9]], 2) == [9, 1]


def test_most_attempts_must_find_everything_for_a_case_to_count() -> None:
    assert probe.two_of_three([True, True, False])
    assert not probe.two_of_three([True, False, False])


def test_ceiling_counts_every_call_at_the_token_caps() -> None:
    assert probe.ceiling(2, Decimal("1"), Decimal("2")) == Decimal(
        2 * (probe.MAX_INPUT_TOKENS + 2 * probe.MAX_TOKENS)
    ) / Decimal(1_000_000)


def test_the_prompt_quotes_no_four_words_of_any_question_asked() -> None:
    def runs(text: str) -> set[tuple[str, ...]]:
        words = re.findall(r"[a-z0-9']+", text.lower())
        return {tuple(words[i : i + 4]) for i in range(len(words) - 3)}

    asked = [
        case.question
        for path in (CASES, probe.NEIGHBOURS)
        for case in load_cases(path)[0]
    ]
    assert not [q for q in asked if runs(q) & runs(probe.PROMPT)]


def test_the_four_questions_to_try_first_are_all_in_the_case_files() -> None:
    assert [c.slug for c in probe._load(None)[:4]] == list(probe.FIRST)


def test_a_dry_run_names_calls_and_ceiling_and_calls_nothing(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert probe.main(["--first"]) == 0
    out = capsys.readouterr().out
    assert "chat calls: 12" in out and "ceiling: $" in out and "--run" in out


def test_an_unknown_case_stops_the_command_before_it_starts(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert probe.main(["--only", "nope"]) == 2
    assert "no such case: nope" in capsys.readouterr().err


def test_a_run_prints_each_way_and_counts_a_rewrite_that_finds_the_section(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    [case] = [c for c in probe._load(None) if c.slug == "neighbour-who-to-report"]
    wrong, right = [_passage(i, "1.1") for i in range(7)], _passage(9, "2.2")

    def fake_hybrid(
        url: str, question: str, vector: Any, model: str, k: int = 6
    ) -> list[Passage]:
        """Put the right chunk 8th for the question and 1st for a rewrite."""
        ranked = [right, *wrong] if question == "smoke report" else [*wrong, right]
        return ranked[:k]

    class Model:
        """Answers every call with the same two queries and token counts."""

        def bind(self, **_: Any) -> "Model":
            return self

        def invoke(self, _: Any) -> SimpleNamespace:
            return SimpleNamespace(
                content="smoke report\nfield centre",
                usage_metadata={"input_tokens": 100, "output_tokens": 10},
            )

    hit = Hit(9, "060", date(2024, 1, 1), "2.2", "h", "x", 0.1)
    monkeypatch.setattr(probe, "hybrid", fake_hybrid)
    monkeypatch.setattr(probe, "nearest", lambda *a, **k: [hit])
    monkeypatch.setattr(probe, "get_embedder", lambda _s: FakeEmbedder(4))
    monkeypatch.setattr(probe, "get_chat_model", lambda _s: Model())
    price = SimpleNamespace(input_per_million=Decimal(1), output_per_million=Decimal(2))
    settings = Settings(database_url="postgresql://x/y", embed_model_name="m")
    out = probe._search_all([case], 3, {}, settings, price)  # type: ignore[arg-type]
    found = out["cases"][case.slug]["found"]
    assert found == {
        "today": [False] * 3,
        "replace": [True] * 3,
        "add": [True] * 3,
        "ten": [True] * 3,
        "add_ten": [True] * 3,
    }
    assert out["cost_usd"] == pytest.approx(3 * 120 / 1_000_000)
    assert "today: 0 of 3 attempts" in capsys.readouterr().out
