"""The create-admin command, against ``FakeUserStore``."""

import logging

import pytest
from fake_users import FakeUserStore

from copilot import users
from copilot.auth import verify_password
from copilot.users import DuplicateUsername, create_admin, main

PASSWORD = "correct horse battery"


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> FakeUserStore:
    fake = FakeUserStore()
    # main() builds a SqlUserStore; the fake takes its place so no database is needed.
    monkeypatch.setattr(users, "SqlUserStore", lambda url: fake)
    return fake


@pytest.fixture
def admin_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@127.0.0.1:1/db")
    monkeypatch.setenv("ADMIN_USERNAME", "root")
    monkeypatch.setenv("ADMIN_PASSWORD", PASSWORD)


def test_create_admin_creates_an_admin_when_none_exists(store: FakeUserStore) -> None:
    assert create_admin(store, "root", PASSWORD) is True
    admins = [u for u in store.all() if u.role == "admin"]
    assert [u.username for u in admins] == ["root"]
    assert verify_password(PASSWORD, admins[0].password_hash)


def test_create_admin_does_nothing_when_an_admin_exists(store: FakeUserStore) -> None:
    existing = store.create("boss", "admin", "hash-1")
    assert create_admin(store, "root", PASSWORD) is False
    assert store.all() == [existing]


def test_create_admin_normalises_the_username(store: FakeUserStore) -> None:
    create_admin(store, "  Root ", PASSWORD)
    assert [u.username for u in store.all()] == ["root"]


def test_create_admin_rejects_a_password_under_12_characters_without_echoing_it(
    store: FakeUserStore,
) -> None:
    with pytest.raises(ValueError) as info:
        create_admin(store, "root", "hunter2-xy")
    assert "hunter2-xy" not in str(info.value)
    assert store.all() == []


@pytest.mark.parametrize("bad", ["ab", "Root!", "-root", "x" * 65, ""])
def test_create_admin_rejects_a_bad_username(store: FakeUserStore, bad: str) -> None:
    with pytest.raises(ValueError):
        create_admin(store, bad, PASSWORD)
    assert store.all() == []


def test_create_admin_raises_duplicate_when_a_customer_has_the_name(
    store: FakeUserStore,
) -> None:
    store.create("root", "customer", "hash-1")
    with pytest.raises(DuplicateUsername):
        create_admin(store, "root", PASSWORD)


def test_main_names_the_missing_variable_and_exits_nonzero(
    store: FakeUserStore,
    admin_env: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.delenv("ADMIN_USERNAME")
    assert main(["create-admin"]) != 0
    assert "ADMIN_USERNAME" in caplog.text
    assert store.all() == []


def test_main_never_logs_the_password(
    store: FakeUserStore,
    admin_env: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    assert main(["create-admin"]) == 0
    assert "created admin 'root'" in caplog.text
    assert PASSWORD not in caplog.text

    caplog.clear()
    store.update(store.all()[0].id, disabled=True)
    monkeypatch.setenv("ADMIN_USERNAME", "second")
    monkeypatch.setenv("ADMIN_PASSWORD", "second-secret-pw")
    assert main(["create-admin"]) == 0
    assert "created admin 'second'" in caplog.text
    assert "second-secret-pw" not in caplog.text


def test_main_never_logs_a_short_password(
    store: FakeUserStore,
    admin_env: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("ADMIN_PASSWORD", "hunter2-xy")
    assert main(["create-admin"]) != 0
    assert "hunter2-xy" not in caplog.text


def test_main_never_logs_a_rejected_setting_value(
    store: FakeUserStore,
    admin_env: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("AUTH_SECRET", "short")
    assert main(["create-admin"]) != 0
    assert "short" not in caplog.text
    assert "auth_secret" in caplog.text
    assert store.all() == []
