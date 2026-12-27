"""The run tables and their store, against a database each test creates and drops."""

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from copilot.db import get_engine
from copilot.metrics import PassageRef, RunMetrics
from copilot.migrate import migrate
from copilot.runs import RateLimited, SqlRunStore, UsageRow
from copilot.users import SqlUserStore

pytestmark = pytest.mark.integration


@pytest.fixture
def store(database: str) -> SqlRunStore:
    migrate(database)
    return SqlRunStore(database)


@pytest.fixture
def user_id(store: SqlRunStore, database: str) -> int:
    return SqlUserStore(database).create("alice", "customer", "hash").id


def start(store: SqlRunStore, user_id: int, per_hour: int = 100) -> int:
    return store.start(user_id, "What is flaring?", uuid4(), "default", per_hour)


def backdate(database: str, run_id: int, minutes: int) -> None:
    with get_engine(database).begin() as connection:
        connection.execute(
            text(
                "UPDATE runs SET created_at = now() - make_interval(mins => :minutes)"
                " WHERE id = :run_id"
            ),
            {"minutes": minutes, "run_id": run_id},
        )


def count(database: str, table: str) -> int:
    with get_engine(database).connect() as connection:
        return int(connection.scalar(text(f"SELECT count(*) FROM {table}")) or 0)


def usage(node: str, cost: str | None) -> UsageRow:
    return UsageRow(
        node=node,
        kind="chat",
        provider="openai",
        model="chat",
        input_tokens=100,
        output_tokens=20,
        cost_usd=None if cost is None else Decimal(cost),
    )


def test_a_started_run_is_stored_as_running_with_its_question_and_asker(
    store: SqlRunStore, user_id: int
) -> None:
    run = store.get(start(store, user_id))
    assert run is not None
    assert (run.user_id, run.username) == (user_id, "alice")
    assert run.question == "What is flaring?"
    assert run.status == "running"
    assert run.draft is None
    assert run.final_answer is None
    assert run.usage == ()
    assert run.cost_usd is None
    assert store.get(run.id + 1000) is None


def test_finish_stores_status_answer_and_usage_rows(
    store: SqlRunStore, user_id: int
) -> None:
    run_id = start(store, user_id)
    rows = [usage("answer", "0.000125"), usage("answer", "0.002000")]
    draft = {"answer": "yes", "citations": [{"chunk_id": 1, "quote": "q"}]}
    store.finish(run_id, "answered", draft, {"answer": "yes"}, rows)
    run = store.get(run_id)
    assert run is not None
    assert run.status == "answered"
    assert run.draft == draft
    assert run.final_answer == {"answer": "yes"}
    assert run.usage == tuple(rows)
    assert run.cost_usd == Decimal("0.002125")

    unpriced = start(store, user_id)
    store.finish(
        unpriced, "failed", None, None, [usage("answer", "0.1"), usage("answer", None)]
    )
    failed = store.get(unpriced)
    assert failed is not None
    assert (failed.draft, failed.final_answer) == (None, None)
    assert failed.cost_usd is None


def test_a_grade_round_trips_through_finish_and_get(
    store: SqlRunStore, user_id: int
) -> None:
    run_id = start(store, user_id)
    grade = {"checks_ok": True, "supported": 0.25, "on_topic": 1.0, "confidence": 0.25}
    store.finish(run_id, "pending_review", {"answer": "x"}, None, [], grade)
    run = store.get(run_id)
    assert run is not None
    assert (run.status, run.final_answer, run.grade) == ("pending_review", None, grade)
    ungraded = start(store, user_id)
    store.finish(ungraded, "failed", None, None, [])
    assert store.get(ungraded).grade is None  # type: ignore[union-attr]


def test_the_cap_counts_failed_and_running_runs_and_reports_retry_after(
    store: SqlRunStore, user_id: int, database: str
) -> None:
    store.finish(start(store, user_id, 2), "failed", None, None, [])
    start(store, user_id, 2)
    with pytest.raises(RateLimited) as limited:
        start(store, user_id, 2)
    assert 0 < limited.value.retry_after <= 3600
    assert count(database, "questions") == 2
    assert count(database, "runs") == 2


def test_runs_older_than_an_hour_do_not_count(
    store: SqlRunStore, user_id: int, database: str
) -> None:
    backdate(database, start(store, user_id, 1), 61)
    start(store, user_id, 1)


def test_parallel_starts_cannot_pass_the_cap_together(
    store: SqlRunStore, user_id: int, database: str
) -> None:
    barrier = threading.Barrier(10)

    def attempt(_: int) -> bool:
        barrier.wait()
        try:
            start(store, user_id, 3)
        except RateLimited:
            return False
        return True

    with ThreadPoolExecutor(max_workers=10) as pool:
        succeeded = list(pool.map(attempt, range(10)))
    assert succeeded.count(True) == 3
    assert count(database, "runs") == 3


def test_expire_stale_fails_only_old_running_runs(
    store: SqlRunStore, user_id: int, database: str
) -> None:
    stale, fresh, answered = (start(store, user_id) for _ in range(3))
    store.finish(answered, "answered", None, None, [])
    backdate(database, stale, 11)
    backdate(database, fresh, 9)
    backdate(database, answered, 11)
    assert store.expire_stale() == 1
    runs = {run.id: run.status for run in store.newest()}
    assert runs == {stale: "failed", fresh: "running", answered: "answered"}


def test_newest_filters_by_user_id_and_username_and_orders_newest_first(
    store: SqlRunStore, user_id: int, database: str
) -> None:
    bob = SqlUserStore(database).create("bob", "customer", "hash").id
    first, second, third = (start(store, u) for u in (user_id, bob, user_id))
    store.finish(first, "answered", None, None, [usage("answer", "0.5")])
    assert [run.id for run in store.newest()] == [third, second, first]
    assert [run.id for run in store.newest(user_id=user_id)] == [third, first]
    assert [run.id for run in store.newest(username="bob")] == [second]
    assert store.newest(user_id=user_id, username="bob") == []
    assert store.newest(username="nobody") == []
    assert [len(run.usage) for run in store.newest()] == [0, 0, 1]


def hold(store: SqlRunStore, user_id: int) -> int:
    run_id = start(store, user_id)
    store.finish(run_id, "pending_review", {"answer": "draft"}, None, [])
    return run_id


def test_resolve_stores_the_review_and_the_outcome_together(
    store: SqlRunStore, user_id: int, database: str
) -> None:
    run_id = hold(store, user_id)
    final = {"answer": "edited"}
    assert store.resolve(run_id, user_id, "edit", "edited", "typo", "edited", final)
    run = store.get(run_id)
    assert run is not None
    assert (run.status, run.final_answer) == ("edited", final)
    with get_engine(database).connect() as connection:
        row = connection.execute(
            text(
                "SELECT decision, edited_answer, note, reviewer_id, r.resolved_at"
                " FROM reviews v JOIN runs r ON r.id = v.run_id"
            )
        ).one()
    assert tuple(row)[:4] == ("edit", "edited", "typo", user_id)
    assert row.resolved_at is not None


def test_resolve_on_a_run_that_is_not_pending_returns_false_and_writes_nothing(
    store: SqlRunStore, user_id: int, database: str
) -> None:
    run_id = start(store, user_id)
    assert not store.resolve(run_id, user_id, "approve", None, None, "approved", {})
    run = store.get(run_id)
    assert run is not None
    assert (run.status, run.final_answer) == ("running", None)
    assert count(database, "reviews") == 0


def test_two_resolves_of_one_run_leave_one_review_and_one_winner(
    store: SqlRunStore, user_id: int, database: str
) -> None:
    run_id = hold(store, user_id)
    barrier = threading.Barrier(2)

    def attempt(decision: str) -> bool:
        barrier.wait()
        approve = decision == "approve"
        return store.resolve(
            run_id,
            user_id,
            "approve" if approve else "reject",
            None,
            None,
            "approved" if approve else "rejected",
            None,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, ["approve", "reject"]))
    assert sorted(results) == [False, True]
    assert count(database, "reviews") == 1
    run = store.get(run_id)
    assert run is not None
    with get_engine(database).connect() as connection:
        decision = connection.scalar(text("SELECT decision FROM reviews"))
    assert run.status == {"approve": "approved", "reject": "rejected"}[decision]


def test_pending_lists_only_pending_review_runs_oldest_first(
    store: SqlRunStore, user_id: int
) -> None:
    first = hold(store, user_id)
    start(store, user_id)
    second = hold(store, user_id)
    done = hold(store, user_id)
    store.resolve(done, user_id, "approve", None, None, "approved", {})
    assert [run.id for run in store.pending()] == [first, second]


def test_thread_id_returns_the_stored_id_or_none(
    store: SqlRunStore, user_id: int
) -> None:
    thread = uuid4()
    run_id = store.start(user_id, "q", thread, "default", 100)
    assert store.thread_id(run_id) == thread
    assert store.thread_id(run_id + 1) is None


def test_resolve_on_a_run_that_already_has_a_review_returns_false_and_changes_nothing(
    store: SqlRunStore, user_id: int, database: str
) -> None:
    run_id = hold(store, user_id)
    with get_engine(database).begin() as connection:
        connection.execute(
            text(
                "INSERT INTO reviews (run_id, decision, reviewer_id)"
                " VALUES (:run_id, 'approve', :user_id)"
            ),
            {"run_id": run_id, "user_id": user_id},
        )
    assert not store.resolve(run_id, user_id, "reject", None, "no", "rejected", None)
    run = store.get(run_id)
    assert run is not None
    assert (run.status, run.final_answer) == ("pending_review", None)
    assert count(database, "reviews") == 1


def test_resolve_with_an_unknown_reviewer_raises_and_leaves_the_run_pending(
    store: SqlRunStore, user_id: int, database: str
) -> None:
    run_id = hold(store, user_id)
    with pytest.raises(IntegrityError):
        store.resolve(run_id, user_id + 999, "approve", None, None, "approved", {})
    run = store.get(run_id)
    assert run is not None
    assert run.status == "pending_review"
    assert count(database, "reviews") == 0


def test_failing_a_held_run_with_no_usage_keeps_its_rows_draft_and_grade(
    store: SqlRunStore, user_id: int
) -> None:
    run_id = start(store, user_id)
    draft, grade = {"answer": "x"}, {"confidence": 0.1}
    store.finish(
        run_id, "pending_review", draft, None, [usage("answer", "0.01")], grade
    )
    store.finish(run_id, "failed", draft, None, (), grade)
    run = store.get(run_id)
    assert run is not None
    assert (run.status, run.draft, run.grade) == ("failed", draft, grade)
    assert len(run.usage) == 1


def test_expire_unreviewed_expires_only_held_runs_older_than_the_ttl(
    store: SqlRunStore, user_id: int, database: str
) -> None:
    old, young = hold(store, user_id), hold(store, user_id)
    running = start(store, user_id)
    failed = start(store, user_id)
    store.finish(failed, "failed", None, None, [])
    answered = start(store, user_id)
    store.finish(answered, "answered", None, None, [])
    approved = hold(store, user_id)
    store.resolve(approved, user_id, "approve", None, None, "approved", {})
    for run_id in (old, running, failed, answered, approved):
        backdate(database, run_id, 61)
    backdate(database, young, 59)
    assert store.expire_unreviewed(timedelta(hours=1)) == 1
    statuses = {run.id: run.status for run in store.newest()}
    assert statuses == {
        old: "expired",
        young: "pending_review",
        running: "running",
        failed: "failed",
        answered: "answered",
        approved: "approved",
    }
    with get_engine(database).connect() as connection:
        resolved = connection.scalar(
            text("SELECT resolved_at FROM runs WHERE id = :id"), {"id": old}
        )
    assert resolved is not None


def test_the_sweep_and_resolve_racing_on_one_run_leave_one_winner(
    store: SqlRunStore, user_id: int, database: str
) -> None:
    run_id = hold(store, user_id)
    backdate(database, run_id, 120)
    barrier = threading.Barrier(2)

    def sweep() -> bool:
        barrier.wait()
        return store.expire_unreviewed(timedelta(hours=1)) == 1

    def review() -> bool:
        barrier.wait()
        return store.resolve(run_id, user_id, "approve", None, None, "approved", {})

    with ThreadPoolExecutor(max_workers=2) as pool:
        swept, reviewed = pool.submit(sweep), pool.submit(review)
        outcomes = (swept.result(), reviewed.result())
    assert sorted(outcomes) == [False, True]
    run = store.get(run_id)
    assert run is not None
    assert run.status == ("expired" if outcomes[0] else "approved")
    assert count(database, "reviews") == (0 if outcomes[0] else 1)


def test_pending_orders_oldest_first_and_breaks_ties_by_id(
    store: SqlRunStore, user_id: int, database: str
) -> None:
    first, second, third = (hold(store, user_id) for _ in range(3))
    with get_engine(database).begin() as connection:
        connection.execute(text("UPDATE runs SET created_at = '2026-01-01'"))
        connection.execute(
            text("UPDATE runs SET created_at = '2025-01-01' WHERE id = :id"),
            {"id": third},
        )
    assert [run.id for run in store.pending()] == [third, first, second]


def test_unseen_lists_only_the_users_outcomes_with_null_seen_at_newest_first(
    store: SqlRunStore, user_id: int, database: str
) -> None:
    bob = SqlUserStore(database).create("bob", "customer", "hash").id
    held = hold(store, user_id)
    answered = start(store, user_id)
    store.finish(answered, "answered", None, None, [])
    approved, rejected, expiring, seen = (hold(store, user_id) for _ in range(4))
    store.resolve(approved, user_id, "approve", None, None, "approved", {})
    store.resolve(rejected, user_id, "reject", None, None, "rejected", None)
    store.resolve(seen, user_id, "approve", None, None, "approved", {})
    assert store.mark_seen(seen, user_id)
    others = hold(store, bob)
    store.resolve(others, user_id, "approve", None, None, "approved", {})
    backdate(database, expiring, 120)
    assert store.expire_unreviewed(timedelta(hours=1)) == 1
    unseen = store.unseen(user_id)
    assert held not in [run.id for run in unseen]
    assert [run.id for run in unseen] == [rejected, approved, expiring]
    assert (unseen[0].username, unseen[0].seen_at) == ("alice", None)


def test_mark_seen_is_idempotent_and_false_for_another_users_run(
    store: SqlRunStore, user_id: int, database: str
) -> None:
    bob = SqlUserStore(database).create("bob", "customer", "hash").id
    run_id = hold(store, user_id)
    store.resolve(run_id, user_id, "approve", None, None, "approved", {})
    assert not store.mark_seen(run_id, bob)
    assert not store.mark_seen(999, user_id)
    before = store.get(run_id)
    assert before is not None and before.seen_at is None
    assert store.mark_seen(run_id, user_id)
    first = store.get(run_id)
    assert first is not None and first.seen_at is not None
    assert store.mark_seen(run_id, user_id)
    again = store.get(run_id)
    assert again is not None and again.seen_at == first.seen_at


def test_mark_seen_on_a_held_run_is_a_true_no_op_until_it_has_an_outcome(
    store: SqlRunStore, user_id: int
) -> None:
    run_id = hold(store, user_id)
    assert store.mark_seen(run_id, user_id)
    held = store.get(run_id)
    assert held is not None and held.seen_at is None
    store.resolve(run_id, user_id, "approve", None, None, "approved", {})
    assert [run.id for run in store.unseen(user_id)] == [run_id]


def set_created(database: str, run_id: int, created_at: str) -> None:
    """Set a run's ``created_at`` to the given timestamp string."""
    with get_engine(database).begin() as connection:
        connection.execute(
            text("UPDATE runs SET created_at = :at WHERE id = :id"),
            {"at": created_at, "id": run_id},
        )


def test_pending_page_returns_the_oldest_runs_first_up_to_the_limit(
    store: SqlRunStore, user_id: int, database: str
) -> None:
    ids = [hold(store, user_id) for _ in range(3)]
    for days, run_id in zip((3, 1, 2), ids, strict=True):
        set_created(database, run_id, f"2026-01-0{days}")
    assert [run.id for run in store.pending_page(None, 2)] == [ids[1], ids[2]]


def test_pending_page_after_a_key_returns_only_later_runs(
    store: SqlRunStore, user_id: int, database: str
) -> None:
    ids = [hold(store, user_id) for _ in range(3)]
    for days, run_id in enumerate(ids, start=1):
        set_created(database, run_id, f"2026-01-0{days}")
    first = store.pending_page(None, 1)[0]
    page = store.pending_page((first.created_at, first.id), 10)
    assert [run.id for run in page] == ids[1:]


def test_pending_page_breaks_a_created_at_tie_by_id(
    store: SqlRunStore, user_id: int, database: str
) -> None:
    ids = [hold(store, user_id) for _ in range(3)]
    for run_id in ids:
        set_created(database, run_id, "2026-01-01")
    first = store.pending_page(None, 1)[0]
    page = store.pending_page((first.created_at, first.id), 10)
    assert [first.id, *(run.id for run in page)] == ids


def test_a_run_resolved_between_pages_is_neither_skipped_nor_repeated(
    store: SqlRunStore, user_id: int, database: str
) -> None:
    ids = [hold(store, user_id) for _ in range(4)]
    for days, run_id in enumerate(ids, start=1):
        set_created(database, run_id, f"2026-01-0{days}")
    first = store.pending_page(None, 2)
    assert store.resolve(first[1].id, user_id, "approve", None, None, "approved", None)
    last = first[-1]
    rest = store.pending_page((last.created_at, last.id), 10)
    assert [run.id for run in rest] == ids[2:]


def test_pending_count_counts_only_pending_review_runs(
    store: SqlRunStore, user_id: int
) -> None:
    hold(store, user_id)
    hold(store, user_id)
    start(store, user_id)
    assert store.pending_count() == 2


def test_pending_page_follows_created_at_order_when_it_differs_from_id_order(
    store: SqlRunStore, user_id: int, database: str
) -> None:
    a, b, c = (hold(store, user_id) for _ in range(3))
    for days, run_id in zip((3, 1, 2), (a, b, c), strict=True):
        set_created(database, run_id, f"2026-01-0{days}")
    key = store.pending_page(None, 1)[0]
    assert key.id == b
    assert [run.id for run in store.pending_page((key.created_at, key.id), 10)] == [
        c,
        a,
    ]


def stored(database: str, sql: str, **params: object) -> list[tuple[object, ...]]:
    with get_engine(database).connect() as connection:
        return [tuple(row) for row in connection.execute(text(sql), params)]


def passage(rank: int, chunk_id: int) -> PassageRef:
    return PassageRef(rank, chunk_id, "D020", f"{rank}.1")


def finish_with(store: SqlRunStore, run_id: int, metrics: RunMetrics) -> None:
    store.finish(run_id, "pending_review", None, None, (), None, metrics)


def test_a_failing_metrics_write_still_stores_the_answer_and_usage(
    store: SqlRunStore,
    user_id: int,
    database: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with get_engine(database).begin() as connection:
        connection.execute(
            text("ALTER TABLE runs ADD CONSTRAINT no_search CHECK (search_seconds < 0)")
        )
    run_id = start(store, user_id)
    secret = "hunter2-secret"
    with caplog.at_level(logging.ERROR):
        store.finish(
            run_id,
            "answered",
            {"text": "d"},
            {"answer": "a"},
            (usage("draft", "0.1"),),
            None,
            RunMetrics(search_seconds=1.0, failure_reason=secret),
        )
    run = store.get(run_id)
    assert run is not None
    assert (run.status, run.final_answer, len(run.usage)) == (
        "answered",
        {"answer": "a"},
        1,
    )
    assert "IntegrityError" in caplog.text
    assert "no_search" not in caplog.text
    assert secret not in caplog.text


def test_finishing_twice_replaces_passages_and_keeps_the_failure_reason(
    store: SqlRunStore, user_id: int, database: str
) -> None:
    first = RunMetrics(search_seconds=1.0, passages=(passage(1, 10), passage(2, 11)))
    failed = RunMetrics(failure_reason="InvalidModelOutput")
    for order in ((first, failed), (failed, first), (first, first)):
        run_id = start(store, user_id)
        finish_with(store, run_id, order[0])
        began = stored(database, "SELECT finished_at FROM runs WHERE id = :i", i=run_id)
        finish_with(store, run_id, order[1])
        assert began[0][0] is not None
        assert (
            stored(database, "SELECT finished_at FROM runs WHERE id = :i", i=run_id)
            == began
        )
        assert stored(
            database,
            "SELECT rank, chunk_id FROM run_passages WHERE run_id = :i ORDER BY rank",
            i=run_id,
        ) == [(1, 10), (2, 11)]
        assert stored(
            database,
            "SELECT search_seconds, failure_reason FROM runs WHERE id = :i",
            i=run_id,
        ) == [(1.0, None if order[0] is order[1] else "InvalidModelOutput")]


def test_a_later_finish_with_passages_replaces_the_earlier_ones(
    store: SqlRunStore, user_id: int, database: str
) -> None:
    run_id = start(store, user_id)
    finish_with(store, run_id, RunMetrics(passages=(passage(1, 10), passage(2, 11))))
    finish_with(store, run_id, RunMetrics(passages=(passage(1, 12),)))
    assert stored(
        database, "SELECT rank, chunk_id FROM run_passages WHERE run_id = :i", i=run_id
    ) == [(1, 12)]


def test_expiry_and_stale_sweep_never_set_finished_at(
    store: SqlRunStore, user_id: int, database: str
) -> None:
    stale = start(store, user_id)
    backdate(database, stale, 11)
    held = start(store, user_id)
    finish_with(store, held, RunMetrics())
    before = stored(database, "SELECT finished_at FROM runs WHERE id = :i", i=held)
    backdate(database, held, 120)
    assert store.expire_stale() == 1
    assert store.expire_unreviewed(timedelta(minutes=30)) == 1
    assert stored(database, "SELECT finished_at FROM runs WHERE id = :i", i=stale) == [
        (None,)
    ]
    assert (
        stored(database, "SELECT finished_at FROM runs WHERE id = :i", i=held) == before
    )


def test_stale_sweep_stores_the_stale_run_reason(
    store: SqlRunStore, user_id: int, database: str
) -> None:
    stale = start(store, user_id)
    backdate(database, stale, 11)
    store.expire_stale()
    assert stored(
        database, "SELECT failure_reason FROM runs WHERE id = :i", i=stale
    ) == [("StaleRun",)]


def test_second_finish_keeps_the_first_step_times_and_fills_missing_ones(
    store: SqlRunStore, user_id: int, database: str
) -> None:
    run_id = start(store, user_id)
    finish_with(store, run_id, RunMetrics(search_seconds=1.0))
    finish_with(store, run_id, RunMetrics(search_seconds=9.0, answer_seconds=2.0))
    assert stored(
        database,
        "SELECT search_seconds, answer_seconds FROM runs WHERE id = :i",
        i=run_id,
    ) == [(1.0, 2.0)]


def test_a_failure_finish_after_a_hold_with_the_same_metrics_object_keeps_one_set(
    store: SqlRunStore, user_id: int, database: str
) -> None:
    run_id = start(store, user_id)
    metrics = RunMetrics(
        search_seconds=1.0,
        answer_seconds=2.0,
        grade_seconds=3.0,
        passages=(passage(1, 10), passage(2, 11)),
    )
    finish_with(store, run_id, metrics)
    metrics.failure_reason = "ConnectionError"
    store.finish(run_id, "failed", None, None, (), None, metrics)
    assert stored(
        database, "SELECT rank, chunk_id FROM run_passages WHERE run_id = :i", i=run_id
    ) == [(1, 10), (2, 11)]
    assert stored(
        database,
        "SELECT search_seconds, answer_seconds, grade_seconds, failure_reason"
        " FROM runs WHERE id = :i",
        i=run_id,
    ) == [(1.0, 2.0, 3.0, "ConnectionError")]


def test_get_returns_the_stored_passages_in_rank_order(
    store: SqlRunStore, user_id: int
) -> None:
    run_id = start(store, user_id)
    assert store.get(run_id).passages == ()  # type: ignore[union-attr]
    finish_with(store, run_id, RunMetrics(passages=(passage(2, 11), passage(1, 10))))
    assert store.get(run_id).passages == (("D020", "1.1"), ("D020", "2.1"))  # type: ignore[union-attr]
