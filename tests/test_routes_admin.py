"""Admin user management: access, validation, temporary passwords."""

import logging
from typing import Any

import pytest
from fake_users import FakeUserStore
from test_routes_auth import PASSWORD, Client, make_app

from copilot import auth

ADMIN_PASSWORD = "admin password 123"


@pytest.fixture
def store() -> FakeUserStore:
    s = FakeUserStore()
    s.create("alice", "customer", auth.hash_password(PASSWORD))
    s.create("revie", "reviewer", auth.hash_password(PASSWORD))
    s.create("boss", "admin", auth.hash_password(ADMIN_PASSWORD))
    return s


@pytest.fixture
def admin(store: FakeUserStore) -> Client:
    c = Client(make_app(store))
    assert c.login("boss", ADMIN_PASSWORD).status_code == 200
    return c


def test_every_admin_route_is_401_logged_out_and_403_for_customers_and_reviewers(
    store: FakeUserStore,
) -> None:
    app = make_app(store)
    calls: list[tuple[str, str, dict[str, Any]]] = [
        ("GET", "/api/admin/users", {}),
        ("POST", "/api/admin/users", {"json": {"username": "bob", "role": "customer"}}),
        ("PATCH", "/api/admin/users/1", {"json": {"disabled": True}}),
        ("POST", "/api/admin/users/1/reset-password", {"json": {}}),
    ]
    for method, path, kw in calls:
        assert Client(app).request(method, path, **kw).status_code == 401, path
        for name in ("alice", "revie"):
            c = Client(app)
            c.login(name)
            assert c.request(method, path, **kw).status_code == 403, (name, path)
    assert store.by_username("bob") is None
    assert store.by_id(1) is not None and not store.by_id(1).disabled  # type: ignore[union-attr]


def test_user_list_never_contains_a_hash_or_password_field(admin: Client) -> None:
    response = admin.get("/api/admin/users")
    assert response.status_code == 200
    users = response.json()
    assert [u["username"] for u in users] == ["alice", "revie", "boss"]
    for u in users:
        assert set(u) == {"id", "username", "role", "disabled", "created_at"}
    assert "argon2" not in response.text


def test_create_returns_a_16_character_temporary_password_that_logs_in(
    admin: Client, store: FakeUserStore
) -> None:
    response = admin.post(
        "/api/admin/users", json={"username": "  Bob.Smith ", "role": "reviewer"}
    )
    assert response.status_code == 201
    body = response.json()
    assert body["user"]["username"] == "bob.smith"
    assert body["user"]["role"] == "reviewer"
    assert "password_hash" not in body["user"]
    assert len(body["temporary_password"]) == 16
    assert store.by_username("bob.smith") is not None
    assert Client(make_app(store)).login("bob.smith", body["temporary_password"])


def test_creating_a_name_that_differs_only_in_case_is_409(admin: Client) -> None:
    response = admin.post(
        "/api/admin/users", json={"username": "ALICE", "role": "admin"}
    )
    assert response.status_code == 409


@pytest.mark.parametrize(
    ("username", "role"),
    [
        ("ab", "customer"),
        ("a b", "customer"),
        ("a" * 65, "customer"),
        ("", "customer"),
        ("abc\x00", "customer"),
        ("abc\x07def", "customer"),
        ("abc\ndef", "customer"),
        ("bob", "root"),
    ],
)
def test_invalid_usernames_and_roles_are_422(
    admin: Client, store: FakeUserStore, username: str, role: str
) -> None:
    response = admin.post("/api/admin/users", json={"username": username, "role": role})
    assert response.status_code == 422
    assert len(store.all()) == 3
    assert "abc" not in response.text


def test_a_form_encoded_body_is_422(admin: Client, store: FakeUserStore) -> None:
    response = admin.post(
        "/api/admin/users", data={"username": "bobby", "role": "customer"}
    )
    assert response.status_code == 422
    assert store.by_username("bobby") is None


def test_patch_changes_role_and_disabled_and_applies_to_that_users_next_request(
    store: FakeUserStore, admin: Client
) -> None:
    other = Client(make_app(store))
    other.login("alice")
    assert other.get("/api/admin/users").status_code == 403
    response = admin.request("PATCH", "/api/admin/users/1", json={"role": "admin"})
    assert response.status_code == 200
    assert response.json()["role"] == "admin"
    assert other.get("/api/admin/users").status_code == 200
    response = admin.request("PATCH", "/api/admin/users/1", json={"disabled": True})
    assert response.json()["disabled"] is True
    assert other.get("/api/admin/users").status_code == 401
    assert (
        admin.request(
            "PATCH", "/api/admin/users/99", json={"disabled": True}
        ).status_code
        == 404
    )
    assert admin.request("PATCH", "/api/admin/users/1", json={}).status_code == 422


def test_an_admin_cannot_disable_or_demote_themselves(
    admin: Client, store: FakeUserStore
) -> None:
    before = store.by_username("boss")
    for body in ({"disabled": True}, {"role": "customer"}, {"role": "reviewer"}):
        response = admin.request("PATCH", "/api/admin/users/3", json=body)
        assert response.status_code == 409, body
        assert store.by_username("boss") == before
    ok = admin.request(
        "PATCH", "/api/admin/users/3", json={"role": "admin", "disabled": False}
    )
    assert ok.status_code == 200


def test_reset_password_invalidates_the_old_password_and_returns_a_working_new_one(
    admin: Client, store: FakeUserStore
) -> None:
    response = admin.post("/api/admin/users/1/reset-password", json={})
    assert response.status_code == 200
    body = response.json()
    assert body["user"]["username"] == "alice"
    assert len(body["temporary_password"]) == 16
    fresh = Client(make_app(store))
    assert fresh.login("alice").status_code == 401
    assert fresh.login("alice", body["temporary_password"]).status_code == 200


def test_reset_password_without_a_json_body_is_422_and_changes_nothing(
    admin: Client, store: FakeUserStore
) -> None:
    path = "/api/admin/users/1/reset-password"
    before = store.by_id(1).password_hash  # type: ignore[union-attr]
    form = admin.post(path, data={"x": "1"})
    bare = admin.post(path)
    assert form.status_code == bare.status_code == 422
    assert store.by_id(1).password_hash == before  # type: ignore[union-attr]


def test_reset_of_an_unknown_id_is_404(admin: Client) -> None:
    assert admin.post("/api/admin/users/99/reset-password", json={}).status_code == 404


def test_temporary_passwords_never_reach_the_logs(
    admin: Client, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    created = admin.post(
        "/api/admin/users", json={"username": "carol", "role": "customer"}
    )
    reset = admin.post("/api/admin/users/1/reset-password", json={})
    listing = admin.get("/api/admin/users")
    for secret in (
        created.json()["temporary_password"],
        reset.json()["temporary_password"],
    ):
        assert secret not in caplog.text
        assert secret not in listing.text
