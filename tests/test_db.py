"""Connection settings and the readiness check's behaviour while a check hangs."""

import threading
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from typing import Any

import pytest
from sqlalchemy import Engine, event
from sqlalchemy.exc import OperationalError

from copilot import db

URL = "postgresql+psycopg://copilot:0ddba11cafe@127.0.0.1:1/copilot"


@pytest.fixture(autouse=True)
def no_check_in_flight(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep a check left hanging by another test out of this one."""
    monkeypatch.setattr(db, "_check", None, raising=False)


@pytest.fixture
def connect_params() -> Iterator[list[dict[str, Any]]]:
    """Record what each new connection hands to the driver."""
    seen: list[dict[str, Any]] = []

    def record(
        dialect: object, record: object, args: object, params: dict[str, Any]
    ) -> None:
        seen.append(dict(params))

    event.listen(Engine, "do_connect", record)
    yield seen
    event.remove(Engine, "do_connect", record)


def test_readiness_connections_drop_a_server_that_stops_responding(
    connect_params: list[dict[str, Any]],
) -> None:
    assert not db.database_ready(URL)
    expected = {
        "connect_timeout": 2,
        "keepalives_idle": 5,
        "keepalives_interval": 2,
        "keepalives_count": 3,
        # Keepalives stay quiet while sent data is still unacknowledged.
        "tcp_user_timeout": 5000,
    }
    assert {key: connect_params[-1].get(key) for key in expected} == expected


def test_other_connections_keep_the_default_socket_timeouts(
    connect_params: list[dict[str, Any]],
) -> None:
    with pytest.raises(OperationalError):
        db.get_engine(URL).connect()
    assert connect_params[-1]["connect_timeout"] == 2
    assert not [
        key for key in connect_params[-1] if key.startswith(("keepalives", "tcp_"))
    ]


def test_probes_during_a_hung_check_queue_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    release = threading.Event()
    submitted: list[Future[None]] = []
    submit = db._checks.submit

    def hang(url: str) -> None:
        release.wait(5)

    def counting_submit(check: Callable[[str], None], url: str) -> Future[None]:
        submitted.append(submit(check, url))
        return submitted[-1]

    monkeypatch.setattr(db, "_select_one", hang)
    monkeypatch.setattr(db, "READY_TIMEOUT_S", 0.05)
    monkeypatch.setattr(db._checks, "submit", counting_submit)

    assert not db.database_ready(URL)
    assert not db.database_ready(URL)
    assert len(submitted) == 1

    release.set()
    submitted[0].result(timeout=5)
    monkeypatch.setattr(db, "READY_TIMEOUT_S", 5)
    assert db.database_ready(URL)
    assert len(submitted) == 2
