"""Held runs pause in the graph and resume when a reviewer decides."""

import json
from dataclasses import replace
from typing import Any
from uuid import uuid4

import pytest
from fake_runs import FakeRunStore
from fake_users import FakeUserStore
from langgraph.checkpoint.memory import InMemorySaver
from test_graph import (
    PASSAGE,
    PRICES,
    QUESTION,
    CountingJudge,
    RecordingModel,
    reply,
    stored,
)

from copilot.graph import (
    AlreadyResolved,
    AskFailed,
    InvalidKeep,
    NotResumable,
    NoValidCitation,
    Pipeline,
)
from copilot.judges.base import Judge
from copilot.judges.fake import FakeJudge
from copilot.judges.llm import LLMJudge
from copilot.llm import FakeChatModel
from copilot.metrics import RunMetrics
from copilot.runs import UsageRow


@pytest.fixture
def runs() -> FakeRunStore:
    users = FakeUserStore()
    users.create("ann", "customer", "hash")
    return FakeRunStore(users)


def build(
    runs: FakeRunStore,
    model: FakeChatModel,
    saver: InMemorySaver,
    p_yes: float = 0.0,
    judge: Judge | None = None,
) -> Pipeline:
    return Pipeline(
        runs,
        lambda question: [PASSAGE],
        model,
        PRICES,
        "test",
        60,
        judge or FakeJudge(p_yes),
        0.5,
        saver,
    )


def held(
    runs: FakeRunStore, saver: InMemorySaver | None = None
) -> tuple[Pipeline, int]:
    asking = build(runs, FakeChatModel(replies=[reply()]), saver or InMemorySaver())
    return asking, asking.ask(1, QUESTION)


SOURCED = {
    "chunk_id": 7,
    "quote": "Noise limits",
    "directive": "060",
    "edition": "2025-03-04",
    "section": "7.10",
}


def test_a_held_ask_pauses_with_pending_review_and_usage_stored_once(
    runs: FakeRunStore,
) -> None:
    _, run_id = held(runs)
    run = stored(runs, run_id)
    assert (run.status, run.final_answer) == ("pending_review", None)
    assert len(run.usage) == 1
    assert runs.pending() == [run]


def test_approve_resumes_and_stores_an_approved_run_with_the_sourced_answer(
    runs: FakeRunStore,
) -> None:
    asking, run_id = held(runs)
    assert asking.review(run_id, 1, "approve", None, "ok") == "approved"
    run = stored(runs, run_id)
    assert run.status == "approved"
    assert run.final_answer == {
        "answer": "038 does.",
        "answerable": True,
        "citations": [SOURCED],
    }
    assert runs.reviews[run_id]["note"] == "ok"


def test_edit_resumes_and_stores_the_reviewers_text_with_the_drafts_valid_citations(
    runs: FakeRunStore,
) -> None:
    asking, run_id = held(runs)
    assert asking.review(run_id, 1, "edit", "Better.", None) == "edited"
    run = stored(runs, run_id)
    assert run.final_answer is not None
    assert run.final_answer["answer"] == "Better."
    assert run.final_answer["citations"] == [SOURCED]
    assert runs.reviews[run_id]["edited_answer"] == "Better."


def test_reject_stores_a_rejected_run_with_no_final_answer(
    runs: FakeRunStore,
) -> None:
    asking, run_id = held(runs)
    assert asking.review(run_id, 1, "reject", None, "no") == "rejected"
    run = stored(runs, run_id)
    assert (run.status, run.final_answer) == ("rejected", None)


def test_resuming_adds_no_usage_rows(runs: FakeRunStore) -> None:
    asking, run_id = held(runs)
    before: tuple[UsageRow, ...] = stored(runs, run_id).usage
    asking.review(run_id, 1, "approve", None, None)
    assert stored(runs, run_id).usage == before


def test_approving_a_forged_citation_releases_the_answer_without_it(
    runs: FakeRunStore,
) -> None:
    forged = {"chunk_id": 999, "quote": "Noise limits"}
    wrong = {"chunk_id": 7, "quote": "not in the chunk"}
    draft = json.loads(reply())
    draft["citations"] += [forged, wrong]
    asking = build(runs, FakeChatModel(replies=[json.dumps(draft)]), InMemorySaver())
    run_id = asking.ask(1, QUESTION)
    asking.review(run_id, 1, "approve", None, None)
    final = stored(runs, run_id).final_answer
    assert final is not None
    assert final["citations"] == [SOURCED]


def test_approving_releases_a_quote_that_differs_in_whitespace(
    runs: FakeRunStore,
) -> None:
    draft = json.loads(reply())
    draft["citations"][0]["quote"] = "Noise\nlimits"
    asking = build(runs, FakeChatModel(replies=[json.dumps(draft)]), InMemorySaver())
    run_id = asking.ask(1, QUESTION)
    asking.review(run_id, 1, "approve", None, None)
    final = stored(runs, run_id).final_answer
    assert final is not None
    # As the model wrote it, not as the directive has it.
    assert final["citations"] == [SOURCED | {"quote": "Noise\nlimits"}]


def test_a_second_review_of_a_resolved_run_raises_not_resumable(
    runs: FakeRunStore,
) -> None:
    asking, run_id = held(runs)
    asking.review(run_id, 1, "approve", None, None)
    with pytest.raises(NotResumable):
        asking.review(run_id, 1, "reject", None, None)
    assert stored(runs, run_id).status == "approved"


def test_a_run_whose_resolve_loses_the_race_raises_already_resolved(
    runs: FakeRunStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    asking, run_id = held(runs)
    monkeypatch.setattr(runs, "resolve", lambda *args, **kwargs: False)
    with pytest.raises(AlreadyResolved):
        asking.review(run_id, 1, "approve", None, None)


def test_a_resume_with_no_checkpoint_does_not_call_the_model_or_change_the_run(
    runs: FakeRunStore,
) -> None:
    model = RecordingModel(replies=[reply()])
    asking = build(runs, model, InMemorySaver())
    run_id = runs.start(1, QUESTION, uuid4(), "test", 60)
    with pytest.raises(NotResumable):
        asking.review(run_id, 1, "approve", None, None)
    with pytest.raises(NotResumable):
        asking.review(999, 1, "approve", None, None)
    assert model.requests == []
    assert stored(runs, run_id).status == "running"


def test_a_new_pipeline_on_the_same_saver_resumes_a_held_run(
    runs: FakeRunStore,
) -> None:
    saver = InMemorySaver()
    _, run_id = held(runs, saver)
    fresh = build(runs, FakeChatModel(), saver)
    assert fresh.review(run_id, 1, "approve", None, None) == "approved"


def test_a_confident_ask_still_ends_answered_without_pausing(
    runs: FakeRunStore,
) -> None:
    saver = InMemorySaver()
    asking = build(runs, FakeChatModel(replies=[reply()]), saver, p_yes=1.0)
    run_id = asking.ask(1, QUESTION)
    assert stored(runs, run_id).status == "answered"
    with pytest.raises(NotResumable):
        asking.review(run_id, 1, "approve", None, None)


@pytest.mark.parametrize("text", [None, "", "  \n"])
def test_an_edit_with_blank_text_is_refused_before_resuming(
    runs: FakeRunStore, text: Any
) -> None:
    asking, run_id = held(runs)
    with pytest.raises(ValueError):
        asking.review(run_id, 1, "edit", text, None)
    assert stored(runs, run_id).status == "pending_review"
    assert asking.review(run_id, 1, "approve", None, None) == "approved"


def test_a_run_that_failed_in_the_model_cannot_be_reviewed(
    runs: FakeRunStore,
) -> None:
    model = RecordingModel(error=RuntimeError("down"))
    asking = build(runs, model, InMemorySaver())
    with pytest.raises(AskFailed) as failure:
        asking.ask(1, QUESTION)
    seen = len(model.requests)
    with pytest.raises(NotResumable):
        asking.review(failure.value.run_id, 1, "approve", None, None)
    assert len(model.requests) == seen
    assert stored(runs, failure.value.run_id).status == "failed"


def test_a_run_that_failed_in_the_judge_cannot_be_reviewed(
    runs: FakeRunStore,
) -> None:
    judge = CountingJudge(fail_on=2)
    model = RecordingModel(replies=[reply()])
    asking = build(runs, model, InMemorySaver(), judge=judge)
    with pytest.raises(AskFailed) as failure:
        asking.ask(1, QUESTION)
    calls, requests = judge.calls, len(model.requests)
    with pytest.raises(NotResumable):
        asking.review(failure.value.run_id, 1, "approve", None, None)
    assert (judge.calls, len(model.requests)) == (calls, requests)
    assert stored(runs, failure.value.run_id).status == "failed"


def test_an_answer_held_without_a_verdict_can_be_approved(runs: FakeRunStore) -> None:
    judge = LLMJudge(FakeChatModel(replies=["maybe"]), PRICES)
    model = FakeChatModel(replies=[reply()])
    asking = build(runs, model, InMemorySaver(), judge=judge)
    run_id = asking.ask(1, QUESTION)
    assert asking.review(run_id, 1, "approve", None, None) == "approved"
    final = stored(runs, run_id).final_answer
    assert final is not None
    assert final["citations"] == [SOURCED]


def test_a_retry_after_losing_the_race_raises_not_resumable(
    runs: FakeRunStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    asking, run_id = held(runs)
    resolve = runs.resolve

    def winner_first(*args: Any) -> bool:
        # Another reviewer's resolve lands first, so this one reports a loss.
        resolve(run_id, 2, "approve", None, None, "approved", {"answer": "x"})
        return False

    monkeypatch.setattr(runs, "resolve", winner_first)
    with pytest.raises(AlreadyResolved):
        asking.review(run_id, 1, "reject", None, None)
    # The run is no longer pending_review, so the retry never touches the graph.
    with pytest.raises(NotResumable):
        asking.review(run_id, 1, "reject", None, None)
    assert stored(runs, run_id).status == "approved"


def test_a_resolve_that_fails_once_can_be_retried_with_a_different_decision(
    runs: FakeRunStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    asking, run_id = held(runs)
    before = stored(runs, run_id).usage
    resolve = runs.resolve
    calls: list[str] = []

    def flaky(*args: Any) -> bool:
        calls.append(args[2])
        if len(calls) == 1:
            raise ConnectionError("db dropped; reply SECRET")
        return resolve(*args)

    monkeypatch.setattr(runs, "resolve", flaky)
    with pytest.raises(ConnectionError) as failure:
        asking.review(run_id, 1, "approve", None, None)
    assert str(failure.value) == "db dropped; reply SECRET"
    assert stored(runs, run_id).status == "pending_review"
    assert asking.review(run_id, 1, "reject", None, "changed") == "rejected"
    assert calls == ["approve", "reject"]
    assert runs.reviews[run_id]["decision"] == "reject"
    assert stored(runs, run_id).usage == before


def test_a_run_stuck_after_a_failed_resolve_resumes_on_a_new_pipeline(
    runs: FakeRunStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    saver = InMemorySaver()
    asking, run_id = held(runs, saver)
    resolve = runs.resolve
    failed: list[int] = []

    def flaky(*args: Any) -> bool:
        if not failed:
            failed.append(1)
            raise ConnectionError("x")
        return resolve(*args)

    monkeypatch.setattr(runs, "resolve", flaky)
    with pytest.raises(ConnectionError):
        asking.review(run_id, 1, "approve", None, None)
    fresh = build(runs, FakeChatModel(), saver)
    assert fresh.review(run_id, 1, "edit", "Fixed.", None) == "edited"


def test_judge_usage_is_stored_once_with_the_hold_and_unchanged_by_review(
    runs: FakeRunStore,
) -> None:
    judge = LLMJudge(FakeChatModel(replies=["no", "no"]), PRICES)
    asking = build(runs, FakeChatModel(replies=[reply()]), InMemorySaver(), judge=judge)
    run_id = asking.ask(1, QUESTION)
    before = stored(runs, run_id)
    assert before.status == "pending_review"
    assert [(r.node, r.kind) for r in before.usage] == [
        ("answer", "chat"),
        ("judge", "judge"),
        ("judge", "judge"),
    ]
    asking.review(run_id, 1, "approve", None, None)
    assert stored(runs, run_id).usage == before.usage


def test_the_review_guard_checks_validity_before_resuming(
    runs: FakeRunStore,
) -> None:
    model = FakeChatModel(replies=[reply(chunk_id=999)])
    asking = build(runs, model, InMemorySaver())
    run_id = asking.ask(1, QUESTION)
    for decision, text in (("approve", None), ("edit", "x")):
        with pytest.raises(NoValidCitation):
            asking.review(run_id, 1, decision, text, None)  # type: ignore[arg-type]
    assert stored(runs, run_id).status == "pending_review"
    assert runs.reviews == {}
    assert asking.review(run_id, 1, "reject", None, None) == "rejected"


def test_a_held_draft_stores_each_citations_validity(runs: FakeRunStore) -> None:
    model = FakeChatModel(replies=[reply(chunk_id=999)])
    run_id = build(runs, model, InMemorySaver()).ask(1, QUESTION)
    draft = stored(runs, run_id).draft
    assert draft is not None
    assert [(c["chunk_id"], c["valid"]) for c in draft["citations"]] == [(999, False)]
    _, ok_id = held(runs)
    ok = stored(runs, ok_id).draft
    assert ok is not None
    assert [c["valid"] for c in ok["citations"]] == [True]
    assert ok["answer"] == "038 does."


def test_a_held_draft_stores_each_citations_source_and_chunk_text(
    runs: FakeRunStore,
) -> None:
    _, run_id = held(runs)
    draft = stored(runs, run_id).draft
    assert draft is not None
    assert draft["citations"] == [
        {
            "chunk_id": 7,
            "quote": "Noise limits",
            "valid": True,
            "directive": "060",
            "edition": "2025-03-04",
            "section": "7.10",
            "heading": "Noise",
            "chunk_text": "Noise limits are set by Directive 038.",
        }
    ]


def test_a_held_draft_citing_an_unretrieved_chunk_stores_none_for_its_source(
    runs: FakeRunStore,
) -> None:
    model = FakeChatModel(replies=[reply(chunk_id=999)])
    run_id = build(runs, model, InMemorySaver()).ask(1, QUESTION)
    draft = stored(runs, run_id).draft
    assert draft is not None
    assert draft["citations"][0] == {
        "chunk_id": 999,
        "quote": "Noise limits",
        "valid": False,
        "directive": None,
        "edition": None,
        "section": None,
        "heading": None,
        "chunk_text": None,
    }


class FailingPut(InMemorySaver):
    """A saver whose write fails once the run is held, as a dropped connection."""

    def __init__(self, runs: FakeRunStore) -> None:
        super().__init__()
        self._runs = runs

    def put(self, *args: Any, **kwargs: Any) -> Any:
        run = self._runs.get(1)
        if run is not None and run.status == "pending_review":
            raise ConnectionError("pool connection dropped")
        return super().put(*args, **kwargs)


def test_a_checkpoint_failure_after_the_hold_fails_the_run_without_duplicating_usage(
    runs: FakeRunStore,
) -> None:
    judge = LLMJudge(FakeChatModel(replies=["no", "no"]), PRICES)
    asking = build(
        runs, FakeChatModel(replies=[reply()]), FailingPut(runs), judge=judge
    )
    # The hold stores the usage before the checkpoint write is attempted.
    with pytest.raises(AskFailed) as failure:
        asking.ask(1, QUESTION)
    assert failure.value.__cause__ is None
    run = stored(runs, failure.value.run_id)
    assert run.status == "failed"
    assert [(r.node, r.kind) for r in run.usage] == [
        ("answer", "chat"),
        ("judge", "judge"),
        ("judge", "judge"),
    ]
    assert run.draft is not None and run.draft["answer"] == "038 does."
    assert run.grade is not None


class SnapshotRuns(FakeRunStore):
    """Keeps a copy of the metrics each finish() was given, in call order."""

    def finish(self, *args: Any, **kwargs: Any) -> None:
        """Snapshot the metrics argument, then store as the fake does."""
        metrics = kwargs.get("metrics") or (args[6] if len(args) > 6 else None)
        self.snapshots.append(replace(metrics) if metrics is not None else None)
        super().finish(*args, **kwargs)

    snapshots: list[RunMetrics | None] = []  # noqa: RUF012 - reset per instance below

    def __init__(self, users: FakeUserStore) -> None:
        """Start with no snapshots."""
        super().__init__(users)
        self.snapshots = []


def test_a_failure_after_the_hold_finishes_again_with_the_same_measurements() -> None:
    users = FakeUserStore()
    users.create("ann", "customer", "hash")
    runs = SnapshotRuns(users)
    judge = LLMJudge(FakeChatModel(replies=["no", "no"]), PRICES)
    asking = build(
        runs, FakeChatModel(replies=[reply()]), FailingPut(runs), judge=judge
    )
    with pytest.raises(AskFailed):
        asking.ask(1, QUESTION)
    hold, fail = runs.snapshots
    assert hold is not None and fail is not None
    assert hold.failure_reason is None
    assert fail.failure_reason == "ConnectionError"
    assert hold.passages == fail.passages != ()
    assert (hold.search_seconds, hold.answer_seconds, hold.grade_seconds) == (
        fail.search_seconds,
        fail.answer_seconds,
        fail.grade_seconds,
    )
    assert fail.grade_seconds is not None


def test_approving_a_resolved_invalid_only_run_raises_not_resumable(
    runs: FakeRunStore,
) -> None:
    model = FakeChatModel(replies=[reply(chunk_id=999)])
    asking = build(runs, model, InMemorySaver())
    run_id = asking.ask(1, QUESTION)
    asking.review(run_id, 1, "reject", None, None)
    with pytest.raises(NotResumable):
        asking.review(run_id, 1, "approve", None, None)


def held_three(runs: FakeRunStore) -> tuple[Pipeline, int]:
    """Hold a draft citing a forged chunk (0) then two valid quotes (1, 2)."""
    draft = json.loads(reply())
    draft["citations"] = [
        {"chunk_id": 999, "quote": "Noise limits"},
        {"chunk_id": 7, "quote": "Noise limits"},
        {"chunk_id": 7, "quote": "Directive 038"},
    ]
    asking = build(runs, FakeChatModel(replies=[json.dumps(draft)]), InMemorySaver())
    return asking, asking.ask(1, QUESTION)


def released_quotes(runs: FakeRunStore, run_id: int) -> list[str]:
    final = stored(runs, run_id).final_answer
    assert final is not None
    return [c["quote"] for c in final["citations"]]


def test_an_edit_with_keep_releases_only_the_kept_citations(
    runs: FakeRunStore,
) -> None:
    asking, run_id = held_three(runs)
    assert asking.review(run_id, 1, "edit", "Better.", None, keep=[2]) == "edited"
    assert released_quotes(runs, run_id) == ["Directive 038"]
    assert "Noise limits" not in released_quotes(runs, run_id)


def test_an_edit_without_keep_releases_every_valid_citation(
    runs: FakeRunStore,
) -> None:
    asking, run_id = held_three(runs)
    asking.review(run_id, 1, "edit", "Better.", None)
    assert released_quotes(runs, run_id) == ["Noise limits", "Directive 038"]


@pytest.mark.parametrize(
    "keep", [[], [1, 1], [3], [-1], [0]], ids=["empty", "dup", "high", "neg", "invalid"]
)
def test_a_refused_keep_leaves_the_run_pending_review(
    runs: FakeRunStore, keep: list[int]
) -> None:
    asking, run_id = held_three(runs)
    with pytest.raises(InvalidKeep):
        asking.review(run_id, 1, "edit", "Better.", None, keep=keep)
    assert stored(runs, run_id).status == "pending_review"
    assert runs.reviews == {}
    assert asking.review(run_id, 1, "edit", "Better.", None, keep=[1]) == "edited"


def test_an_edit_with_an_empty_keep_is_refused_before_resuming(
    runs: FakeRunStore,
) -> None:
    asking, run_id = held_three(runs)
    with pytest.raises(InvalidKeep):
        asking.review(run_id, 1, "edit", "Better.", None, keep=[])


def test_an_edit_with_a_duplicate_keep_index_is_refused(runs: FakeRunStore) -> None:
    asking, run_id = held_three(runs)
    with pytest.raises(InvalidKeep):
        asking.review(run_id, 1, "edit", "Better.", None, keep=[2, 2])


@pytest.mark.parametrize("index", [3, -1])
def test_an_edit_with_an_out_of_range_or_negative_keep_index_is_refused(
    runs: FakeRunStore, index: int
) -> None:
    asking, run_id = held_three(runs)
    with pytest.raises(InvalidKeep):
        asking.review(run_id, 1, "edit", "Better.", None, keep=[1, index])


def test_an_edit_keeping_an_invalid_citation_is_refused(runs: FakeRunStore) -> None:
    asking, run_id = held_three(runs)
    with pytest.raises(InvalidKeep):
        asking.review(run_id, 1, "edit", "Better.", None, keep=[0])


@pytest.mark.parametrize("bad", [True, "a", 1.0])
def test_an_edit_with_a_non_integer_keep_index_is_refused(
    runs: FakeRunStore, bad: Any
) -> None:
    asking, run_id = held_three(runs)
    with pytest.raises(InvalidKeep):
        asking.review(run_id, 1, "edit", "Better.", None, keep=[bad])


def test_a_retried_edit_after_a_failed_resolve_still_honours_keep(
    runs: FakeRunStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    asking, run_id = held_three(runs)
    resolve = runs.resolve
    failed: list[int] = []

    def flaky(*args: Any) -> bool:
        if not failed:
            failed.append(1)
            raise ConnectionError("x")
        return resolve(*args)

    monkeypatch.setattr(runs, "resolve", flaky)
    with pytest.raises(ConnectionError):
        asking.review(run_id, 1, "edit", "Better.", None, keep=[1])
    assert asking.review(run_id, 1, "edit", "Better.", None, keep=[2]) == "edited"
    assert released_quotes(runs, run_id) == ["Directive 038"]


def test_keep_is_ignored_for_an_approve(runs: FakeRunStore) -> None:
    asking, run_id = held_three(runs)
    asking.review(run_id, 1, "approve", None, None, keep=[9])
    assert released_quotes(runs, run_id) == ["Noise limits", "Directive 038"]
