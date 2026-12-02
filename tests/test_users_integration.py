"""The users table and its store, against a database each test creates and drops."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from copilot.db import get_engine
from copilot.migrate import migrate
from copilot.users import DuplicateUsername, SqlUserStore, main

pytestmark = pytest.mark.integration


@pytest.fixture
def store(database: str) -> SqlUserStore:
    migrate(database)
    return SqlUserStore(database)


def test_create_then_lookup_by_username_and_id_returns_the_user(
    store: SqlUserStore,
) -> None:
    created = store.create("alice", "customer", "hash-1")
    assert created.username == "alice"
    assert created.role == "customer"
    assert created.disabled is False
    assert created.password_hash == "hash-1"
    assert store.by_username("alice") == created
    assert store.by_id(created.id) == created
    assert store.by_username("bob") is None
    assert store.by_id(created.id + 1000) is None


def test_creating_the_same_username_twice_raises_duplicate_username(
    store: SqlUserStore,
) -> None:
    store.create("alice", "customer", "hash-1")
    with pytest.raises(DuplicateUsername):
        store.create("alice", "reviewer", "hash-2")


def test_the_table_rejects_an_upper_case_username_a_short_one_and_an_unknown_role(
    database: str,
) -> None:
    migrate(database)
    engine = get_engine(database)
    bad_rows = [
        ("Alice", "customer"),
        ("ab", "customer"),
        ("alice", "superuser"),
    ]
    for username, role in bad_rows:
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO users (username, password_hash, role)"
                    " VALUES (:username, 'h', :role)"
                ),
                {"username": username, "role": role},
            )


def test_update_disables_and_re_enables_and_changes_role(store: SqlUserStore) -> None:
    user = store.create("alice", "customer", "hash-1")
    disabled = store.update(user.id, disabled=True)
    assert disabled is not None
    assert disabled.disabled is True
    assert disabled.role == "customer"
    reenabled = store.update(user.id, disabled=False, role="reviewer")
    assert reenabled is not None
    assert reenabled.disabled is False
    assert reenabled.role == "reviewer"
    assert store.by_id(user.id) == reenabled


def test_update_of_an_unknown_id_returns_none(store: SqlUserStore) -> None:
    assert store.update(999_999, role="admin") is None


def test_set_password_replaces_the_hash_and_reports_unknown_ids(
    store: SqlUserStore,
) -> None:
    user = store.create("alice", "customer", "hash-1")
    assert store.set_password(user.id, "hash-2") is True
    stored = store.by_id(user.id)
    assert stored is not None
    assert stored.password_hash == "hash-2"
    assert store.set_password(999_999, "hash-3") is False


def test_has_admin_is_false_until_an_admin_exists_and_ignores_disabled_ones(
    store: SqlUserStore,
) -> None:
    assert store.has_admin() is False
    admin = store.create("root", "admin", "hash-1")
    assert store.has_admin() is True
    store.update(admin.id, disabled=True)
    assert store.has_admin() is False


def test_all_lists_users_in_id_order(store: SqlUserStore) -> None:
    first = store.create("alice", "customer", "h")
    second = store.create("bob", "reviewer", "h")
    third = store.create("carol", "admin", "h")
    assert [user.id for user in store.all()] == [first.id, second.id, third.id]


def test_running_main_twice_creates_one_admin(
    database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    migrate(database)
    monkeypatch.setenv("ADMIN_USERNAME", "root")
    monkeypatch.setenv("ADMIN_PASSWORD", "correct horse battery")
    assert main(["create-admin"]) == 0
    assert main(["create-admin"]) == 0
    admins = [user for user in SqlUserStore(database).all() if user.role == "admin"]
    assert [user.username for user in admins] == ["root"]
