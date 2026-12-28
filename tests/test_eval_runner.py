"""Asking cases through the real pipeline, and what outages do to a run."""

import json
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import uuid4

import httpx2
import openai
import pytest
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatResult
from langsmith.utils import get_env_var, tracing_is_enabled
from pydantic import Field
from sqlalchemy.exc import OperationalError

from copilot.evals.cases import Case
from copilot.evals.runner import Attempt, MemoryRuns, RunResult, run_cases
from copilot.graph import Retriever
from copilot.judges.base import Decision, Judge, JudgeError, UnreadableReply
from copilot.judges.fake import FakeJudge
from copilot.llm import EmbeddingError, FakeChatModel
from copilot.metrics import RunMetrics
from copilot.runs import UsageRow
from copilot.search import Hit, Passage
from copilot.settings import Settings
from copilot.usage import Price
from copilot.wiring import Parts

RULE = "Licensees must obtain a permit above 5% H2S."
PASSAGE = Passage(7, "060", date(2026, 3, 27), "3.3.1", "Permits", RULE, 0.5)
REQUEST = httpx2.Request("POST", "http://gateway.invalid/v1")
DOWN = openai.APIConnectionError(request=REQUEST)
CALL = Decimal("0.000015")  # 10 tokens in and 5 out at a dollar a million
MARK = Decimal("0.01")


def refused_by_gateway(status: int) -> openai.APIStatusError:
    response = httpx2.Response(status, request=REQUEST)
    return openai.APIStatusError("secret-key-123", response=response, body=None)


def reply(quote: str = "obtain a permit", answerable: bool = True) -> str:
    cited = [{"chunk_id": 7, "quote": quote}] if answerable else []
    return json.dumps(
        {"answer": "Above 5% H2S.", "citations": cited, "answerable": answerable}
    )


class Script(FakeChatModel):
    """Plays its steps in order, raising the exceptions; then answers well."""

    steps: list[Any] = Field(default_factory=list)

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        step = self.steps.pop(0) if self.steps else reply()
        if isinstance(step, BaseException):
            raise step
        self.replies = [step]
        return super()._generate(messages, stop, run_manager, **kwargs)


class Marker:
    """Plays its steps in order, raising the exceptions; then says yes."""

    name = "marker"

    def __init__(self, *steps: Any) -> None:
        self.steps = list(steps)
        self.calls = 0

    def decide(self, question: str, fields: dict[str, str]) -> Decision:
        self.calls += 1
        step = self.steps.pop(0) if self.steps else 1.0
        if isinstance(step, BaseException):
            raise step
        row = UsageRow("judge", "judge", "litellm", "m", 1, 1, MARK)
        return Decision(p_yes=step, usage=(row,))


def broken_mark(cause: Exception | None = None) -> JudgeError:
    row = UsageRow("judge", "judge", "litellm", "m", 1, 1, MARK)
    error = JudgeError("no verdict", () if cause else (row,))
    error.__cause__ = cause
    return error


def unreadable() -> UnreadableReply:
    return UnreadableReply(
        "no verdict", (UsageRow("judge", "judge", "litellm", "m", 1, 1, MARK),)
    )


def retriever(*steps: Any) -> Retriever:
    """Return a search that plays its steps, then finds the passage."""
    left = list(steps)

    def retrieve(question: str) -> list[Passage]:
        step = left.pop(0) if left else [PASSAGE]
        if isinstance(step, BaseException):
            raise step
        return list(step)

    return retrieve


def case(slug: str = "permit", **changes: Any) -> Case:
    values: dict[str, Any] = {
        "slug": slug,
        "level": "curious",
        "question": "When is a permit needed?",
        "expected_answer": "Above 5% H2S.",
        "answerable": True,
        "must_include": ["5%"],
        "expected_sections": ["060 3.3.1"],
    }
    return Case.model_validate(values | changes)


@pytest.fixture(autouse=True)
def lookups(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, ...]]:
    """Answer the distance lookup with 0.25 and return the calls made."""
    calls: list[tuple[Any, ...]] = []

    def nearest(*args: Any) -> list[Hit]:
        calls.append(args)
        return [Hit(7, "060", date(2026, 3, 27), "3.3.1", "Permits", RULE, 0.25)]

    monkeypatch.setattr("copilot.evals.runner.nearest", nearest)
    return calls


@pytest.fixture(autouse=True)
def waits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Skip the waits before retries and return their lengths."""
    waited: list[float] = []
    monkeypatch.setattr("copilot.evals.runner.time.sleep", waited.append)
    return waited


def run(
    *steps: Any,
    cases: list[Case] | None = None,
    marker: Judge | None = None,
    judge: Judge | None = None,
    retrieve: Retriever | None = None,
    embed_query: Callable[[str], list[float]] = lambda question: [0.5],
    repeat: int = 1,
    progress: Callable[[Attempt], None] = lambda attempt: None,
) -> RunResult:
    parts = Parts(
        embed_query,
        retrieve or retriever(),
        Script(steps=list(steps)),
        judge or FakeJudge(),
        {"fake": Price(Decimal(1), Decimal(1))},
        Settings(database_url="postgresql://db", embed_model_name="embedder"),
    )
    return run_cases(
        cases or [case()], parts, marker or Marker(), repeat, progress=progress
    )


def outcomes(result: RunResult) -> list[str]:
    return [attempt.outcome for attempt in result.attempts]


def test_an_answer_is_scored_with_all_that_explains_it() -> None:
    result = run()
    [attempt] = result.attempts
    assert (result.complete, result.stopped) == (True, None)
    assert (attempt.slug, attempt.number, attempt.outcome) == ("permit", 1, "answered")
    assert (attempt.answer, attempt.retrieved) == ("Above 5% H2S.", ["060 3.3.1"])
    assert attempt.citations == [
        {
            "quote": "obtain a permit",
            "chunk_id": 7,
            "directive": "060",
            "section": "3.3.1",
            "valid": True,
        }
    ]
    assert attempt.checks.passed is True
    assert attempt.grade is not None and attempt.grade["confidence"] == 1.0
    assert [(c["name"], c["reply"]) for c in attempt.judge_calls] == [
        ("supported", 1.0),
        ("on_topic", 1.0),
        ("correct", 1.0),
    ]
    assert attempt.judge_calls[0]["fields"]["cited text"] == RULE
    assert attempt.cost_usd == CALL + MARK
    assert attempt.latency_s > 0
    assert (attempt.error_kind, attempt.error_status) == (None, None)


def test_every_case_is_asked_the_given_number_of_times() -> None:
    seen: list[Attempt] = []
    result = run(cases=[case("a"), case("b")], repeat=2, progress=seen.append)
    assert [(a.slug, a.number) for a in result.attempts] == [
        ("a", 1),
        ("a", 2),
        ("b", 1),
        ("b", 2),
    ]
    assert seen == result.attempts


def test_a_refusal_is_marked_though_the_app_does_not_grade_it() -> None:
    refusable = case(answerable=False, expected_sections=[])
    [attempt] = run(reply(answerable=False), cases=[refusable]).attempts
    assert (attempt.outcome, attempt.checks.passed) == ("refused", True)
    assert [c["name"] for c in attempt.judge_calls] == ["correct"]


def test_a_low_grade_is_held_and_keeps_the_apps_replies() -> None:
    [attempt] = run(judge=FakeJudge(0.25)).attempts
    assert (attempt.outcome, attempt.checks.correct) == ("held", True)
    assert [c["reply"] for c in attempt.judge_calls] == [0.25, 0.25, 1.0]


def test_a_no_from_the_marker_fails_the_attempt_but_not_the_run() -> None:
    result = run(marker=Marker(0.0))
    assert result.attempts[0].checks.passed is False
    assert result.complete


def test_one_connection_error_is_retried_and_the_run_is_complete() -> None:
    result = run(DOWN)
    assert outcomes(result) == ["answered"]
    assert result.complete


def test_a_retry_waits_so_that_a_busy_gateway_can_recover(
    waits: list[float],
) -> None:
    run(refused_by_gateway(429))
    run(marker=Marker(broken_mark(refused_by_gateway(429))))
    assert waits == [5.0, 5.0]


def test_nothing_waits_without_a_retry(waits: list[float]) -> None:
    run()
    run(refused_by_gateway(402))
    run(*[DOWN] * 2)
    assert waits == [5.0]


def test_three_error_attempts_in_a_row_stop_the_run() -> None:
    result = run(*[DOWN] * 6, repeat=5)
    assert outcomes(result) == ["error"] * 3
    assert (result.complete, result.stopped) == (
        False,
        "3 attempts in a row ended in an error",
    )
    first = result.attempts[0]
    assert (first.error_kind, first.error_status) == ("APIConnectionError", None)
    assert (first.checks.passed, first.answer, first.judge_calls) == (None, None, [])


def test_a_success_resets_the_error_count() -> None:
    down = [DOWN] * 4
    result = run(*down, reply(), *down, repeat=5)
    assert outcomes(result) == ["error", "error", "answered", "error", "error"]
    assert (result.complete, result.stopped) == (False, None)


@pytest.mark.parametrize("status", [401, 402, 403])
@pytest.mark.parametrize("failing", ["chat model", "embedder", "app judge", "marker"])
def test_a_402_stops_the_run_at_once_without_a_retry(status: int, failing: str) -> None:
    refused = refused_by_gateway(status)
    marker = Marker(broken_mark(refused)) if failing == "marker" else Marker()
    result = run(
        *([refused] if failing == "chat model" else []),
        retrieve=retriever(EmbeddingError("secret-key-123", status))
        if failing == "embedder"
        else None,
        judge=Marker(broken_mark(refused)) if failing == "app judge" else None,
        marker=marker,
        repeat=3,
    )
    assert (result.complete, result.stopped) == (False, f"HTTP {status}")
    expected = "answered" if failing == "marker" else "error"
    assert outcomes(result) == [expected]
    assert marker.calls == (1 if failing == "marker" else 0)
    assert "secret" not in repr(result)


def test_another_status_is_retried() -> None:
    assert run(refused_by_gateway(500)).complete


def test_a_database_error_is_error_and_never_failed() -> None:
    lost = OperationalError("SELECT secret", {}, Exception("gone"))
    result = run(retrieve=retriever(lost, lost))
    assert outcomes(result) == ["error"]
    assert result.attempts[0].error_kind == "OperationalError"
    assert not result.complete


def test_invalid_output_twice_is_failed_and_the_run_goes_on() -> None:
    result = run("not JSON", "not JSON", repeat=2)
    assert outcomes(result) == ["failed", "answered"]
    failed = result.attempts[0]
    assert (failed.error_kind, failed.checks.passed) == ("InvalidOutput", False)
    assert failed.retrieved == ["060 3.3.1"]
    assert failed.cost_usd == 2 * CALL
    assert result.complete


def test_an_unclassified_exception_is_failed_and_names_its_type() -> None:
    result = run(retrieve=retriever(RuntimeError("secret-key-123")))
    assert outcomes(result) == ["failed"]
    assert result.attempts[0].error_kind == "RuntimeError"
    assert "secret" not in repr(result)


def test_a_failed_search_does_not_keep_the_previous_attempts_chunks() -> None:
    result = run(retrieve=retriever([PASSAGE], RuntimeError()), repeat=2)
    assert [a.retrieved for a in result.attempts] == [["060 3.3.1"], []]


@pytest.mark.parametrize(
    "broken",
    [broken_mark(DOWN), broken_mark(), unreadable(), ValueError()],
    ids=repr,
)
def test_a_failed_marker_call_keeps_the_answer_and_its_outcome(
    broken: Exception,
) -> None:
    marker = Marker(broken, broken)
    result = run(marker=marker, repeat=2)
    assert marker.calls == 3
    first = result.attempts[0]
    assert (first.outcome, first.answer) == ("answered", "Above 5% H2S.")
    assert (first.checks.correct, first.checks.facts) == (None, True)
    assert first.judge_calls[-1]["reply"] is None
    assert (result.complete, result.stopped) == (False, None)
    assert len(result.attempts) == 2


@pytest.mark.parametrize("broken", [broken_mark(DOWN), broken_mark()], ids=repr)
def test_a_marker_that_recovers_leaves_the_run_complete(broken: Exception) -> None:
    result = run(marker=Marker(broken))
    assert result.complete
    paid = len(broken.usage) if isinstance(broken, JudgeError) else 0
    assert result.attempts[0].cost_usd == CALL + MARK * (1 + paid)


def test_an_unreadable_live_verdict_holds_the_answer_and_it_is_still_marked() -> None:
    result = run(judge=Marker(unreadable()))
    [attempt] = result.attempts
    assert (attempt.outcome, attempt.checks.passed) == ("held", False)
    assert [call["reply"] for call in attempt.judge_calls] == [None, None, 1.0]
    assert result.complete
    assert attempt.cost_usd == CALL + 2 * MARK


def test_judge_inputs_are_saved_for_an_answer_held_before_judging() -> None:
    [attempt] = run(reply(quote="made up")).attempts
    assert attempt.outcome == "held"
    supported, on_topic, _ = attempt.judge_calls
    assert (supported["reply"], on_topic["reply"]) == (None, None)
    assert supported["fields"]["cited text"] == RULE
    assert attempt.citations[0]["valid"] is False


def test_the_cost_of_a_retried_attempt_counts_both_tries() -> None:
    unsure = JudgeError(
        "down", (UsageRow("judge", "judge", "litellm", "m", 1, 1, MARK),)
    )
    unsure.__cause__ = DOWN
    [attempt] = run(judge=Marker(unsure, 1.0, 1.0)).attempts
    # Two answers; one failed judge call, then two; one mark.
    assert attempt.cost_usd == 2 * CALL + 4 * MARK


def test_one_unknown_cost_makes_the_attempts_cost_unknown() -> None:
    row = UsageRow("judge", "judge", "litellm", "m", 1, 1, None)
    broken = JudgeError("no verdict", (row,))
    assert run(marker=Marker(broken)).attempts[0].cost_usd is None


@pytest.mark.parametrize("where", ["ask", "mark", "lookup"])
def test_an_interrupt_keeps_the_attempts_so_far(where: str) -> None:
    stop = KeyboardInterrupt()

    def embed_query(question: str) -> list[float]:
        if where == "lookup" and question.startswith("Where"):
            raise stop
        return [0.5]

    result = run(
        *([reply(), stop] if where == "ask" else []),
        cases=[case("a"), case("b", question="Where is a permit needed?")],
        marker=Marker(1.0, stop) if where == "mark" else None,
        embed_query=embed_query,
    )
    assert [a.slug for a in result.attempts] == ["a"]
    assert (result.complete, result.stopped) == (False, "interrupted")


def test_every_attempt_records_the_closest_distance(
    lookups: list[tuple[Any, ...]],
) -> None:
    result = run("not JSON", "not JSON", DOWN, DOWN, repeat=3)
    assert outcomes(result) == ["failed", "error", "answered"]
    assert [a.closest_distance for a in result.attempts] == [0.25] * 3
    assert lookups == [("postgresql://db", [0.5], 1, "embedder")]


@pytest.mark.parametrize("status", [None, 402])
def test_a_failed_distance_lookup_leaves_it_empty_and_the_run_complete(
    status: int | None,
) -> None:
    def embed_query(question: str) -> list[float]:
        raise EmbeddingError("down", status)

    result = run(embed_query=embed_query)
    assert result.attempts[0].closest_distance is None
    assert (result.complete, result.stopped) == (True, None)


def test_no_stored_chunk_leaves_the_distance_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("copilot.evals.runner.nearest", lambda *args: [])
    result = run()
    assert result.attempts[0].closest_distance is None
    assert result.complete


def test_the_marker_is_never_traced(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    get_env_var.cache_clear()  # type: ignore[attr-defined]
    traced: list[Any] = []

    class Watcher(Marker):
        def decide(self, question: str, fields: dict[str, str]) -> Decision:
            traced.append(tracing_is_enabled())
            return super().decide(question, fields)

    try:
        run(marker=Watcher())
    finally:
        get_env_var.cache_clear()  # type: ignore[attr-defined]
    assert traced == [False]


def test_a_crash_keeps_the_paid_attempts() -> None:
    def progress(attempt: Attempt) -> None:
        raise BrokenPipeError("secret")

    result = run(repeat=2, progress=progress)
    assert len(result.attempts) == 1
    assert (result.complete, result.stopped) == (False, "BrokenPipeError")


def test_runs_in_memory_have_no_hourly_cap_and_no_reviews() -> None:
    runs = MemoryRuns()
    thread = uuid4()
    assert [runs.start(0, "q", thread, "p", 1) for _ in range(3)] == [1, 2, 3]
    assert (runs.thread_id(1), runs.thread_id(9), runs.get(9)) == (thread, None, None)
    with pytest.raises(NotImplementedError):
        runs.resolve(1, 1, "approve", None, None, "approved", None)


def test_memory_runs_accepts_metrics_and_stores_nothing() -> None:
    runs = MemoryRuns()
    run_id = runs.start(0, "q", uuid4(), "p", 1)
    metrics = RunMetrics(search_seconds=1.0, failure_reason="X")
    runs.finish(run_id, "answered", None, {"answer": "a"}, (), None, metrics)
    run = runs.get(run_id)
    assert run is not None
    assert run.status == "answered"
    assert not hasattr(run, "search_seconds")
