"""The loop that fails runs whose process was lost, and its place in the app."""

import asyncio
import logging
import threading
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from fake_runs import FakeRunStore
from fake_users import FakeUserStore
from sqlalchemy.exc import OperationalError
from test_routes_auth import SECRET, make_app

from copilot.cleaner import expire_loop
from copilot.runs import SqlRunStore

PASSWORD = "0ddba11cafe"
TTL = timedelta(hours=72)
URL = f"postgresql+psycopg://copilot:{PASSWORD}@127.0.0.1:1/copilot"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("DATABASE_URL", "AUTH_SECRET", "ENV"):
        monkeypatch.delenv(name, raising=False)


class CountingRunStore(FakeRunStore):
    """Records the thread of each cleaning; raises ``errors`` first, in order."""

    def __init__(self, *errors: Exception) -> None:
        super().__init__(FakeUserStore())
        self.errors = list(errors)
        self.threads: list[int] = []
        self.ttls: list[timedelta] = []
        self.unreviewed_error: Exception | None = None

    def expire_stale(self) -> int:
        self.threads.append(threading.get_ident())
        if self.errors:
            raise self.errors.pop(0)
        return 0

    def expire_unreviewed(self, ttl: timedelta) -> int:
        self.ttls.append(ttl)
        if self.unreviewed_error:
            raise self.unreviewed_error
        return 0


async def until(done: Callable[[], bool]) -> None:
    async with asyncio.timeout(5):
        while not done():
            await asyncio.sleep(0.001)


def run_loop(
    runs: CountingRunStore,
    interval: float,
    calls: int,
    done: Callable[[], bool] | None = None,
) -> None:
    async def main() -> None:
        task = asyncio.create_task(expire_loop(runs, URL, TTL, interval))
        # ``threads`` is recorded as a sweep starts; ``done`` names a later step.
        await until(done or (lambda: len(runs.threads) >= calls))
        assert not task.done()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(main())


def test_the_loop_expires_at_once_then_again_after_the_interval() -> None:
    # An interval the test cannot outwait: the first call does not wait for it.
    at_once = CountingRunStore()
    run_loop(at_once, 60, 1)
    assert len(at_once.threads) == 1
    repeated = CountingRunStore()
    run_loop(repeated, 0.01, 2)
    # Off the event loop, which a slow database would otherwise stall.
    assert threading.get_ident() not in repeated.threads


def test_the_loop_survives_an_error_without_logging_the_database_url(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    runs = CountingRunStore(
        ValueError(f"cannot parse {URL}"),
        OperationalError("UPDATE runs", {}, Exception(f"refused for {PASSWORD}")),
    )
    run_loop(runs, 0.01, 3)
    assert "ValueError" in caplog.text
    assert "refused for ***" in caplog.text
    assert PASSWORD not in caplog.text


def test_the_loop_runs_both_sweeps_each_tick() -> None:
    runs = CountingRunStore()
    run_loop(runs, 0.01, 2)
    assert len(runs.ttls) >= 1
    assert set(runs.ttls) == {TTL}


def test_a_failing_sweep_is_logged_without_the_password_and_the_other_still_runs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    stale_fails = CountingRunStore(ValueError(f"cannot parse {URL}"))
    # The unreviewed sweep has run once the stale one has failed.
    run_loop(stale_fails, 60, 1, lambda: len(stale_fails.ttls) >= 1)
    assert "could not expire stale runs" in caplog.text
    assert "unreviewed runs" not in caplog.text
    caplog.clear()
    unreviewed_fails = CountingRunStore()
    unreviewed_fails.unreviewed_error = ValueError(f"cannot parse {URL}")
    # A second stale sweep means the loop outlived the failed unreviewed one.
    run_loop(unreviewed_fails, 0.01, 2)
    assert "could not expire unreviewed runs" in caplog.text
    assert "stale runs" not in caplog.text
    assert PASSWORD not in caplog.text


def test_both_sweeps_failing_in_one_tick_do_not_stop_the_next_tick(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    runs = CountingRunStore(ValueError(f"cannot parse {URL}"))
    runs.unreviewed_error = ValueError(f"cannot parse {URL}")
    run_loop(runs, 0.01, 2, lambda: len(runs.threads) >= 2 and len(runs.ttls) >= 2)
    assert "could not expire stale runs" in caplog.text
    assert "could not expire unreviewed runs" in caplog.text
    assert PASSWORD not in caplog.text


def lifespan(app: Any, inside: Callable[[], bool]) -> None:
    async def main() -> None:
        async with app.router.lifespan_context(app):
            # A task cancelled before its first step records nothing: let it start.
            await asyncio.sleep(0)
            await until(inside)

    asyncio.run(main())


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[list[Any]]:
    """Stand in for the loop; each start is ``[runs, url, how it ended, ttl]``."""
    starts: list[list[Any]] = []

    async def loop(runs: Any, url: str, review_ttl: timedelta) -> None:
        start = [runs, url, "running", review_ttl]
        starts.append(start)
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            # A step after the cancel proves shutdown waits for the task.
            await asyncio.sleep(0.01)
            start[2] = "cancelled"
            raise

    monkeypatch.setattr("copilot.api.expire_loop", loop)
    return starts


def test_shutdown_cancels_the_cleaner(started: list[list[Any]]) -> None:
    runs = CountingRunStore()
    lifespan(make_app(FakeUserStore(), runs), lambda: bool(started))
    assert started == [[runs, "", "cancelled", timedelta(hours=72)]]


def test_a_database_url_alone_starts_the_cleaner_on_the_database(
    started: list[list[Any]],
) -> None:
    lifespan(make_app(FakeUserStore(), database_url=URL), lambda: bool(started))
    [[runs, url, ended, ttl]] = started
    assert ttl == timedelta(hours=72)
    assert isinstance(runs, SqlRunStore)
    assert (url, ended) == (URL, "cancelled")


def test_the_cleaner_does_not_start_without_a_run_store_or_database_url(
    started: list[list[Any]],
) -> None:
    lifespan(make_app(FakeUserStore(), auth_secret=SECRET), lambda: True)
    assert started == []
