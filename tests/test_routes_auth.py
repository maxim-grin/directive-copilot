"""Login, session cookie and deny-by-default for API routes."""

import asyncio
import logging
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2
import jwt
import pytest
from fake_users import FakeUserStore
from pydantic import SecretStr

from copilot import auth
from copilot.api import create_app
from copilot.graph import Pipeline
from copilot.routes.deps import current_user, require_role
from copilot.runs import RunStore
from copilot.settings import Settings
from copilot.users import Role, User

SECRET = "s" * 32
PASSWORD = "correct horse battery"
BAD = {"detail": "Incorrect username or password"}


class Client:
    """One cookie-keeping client over an in-process app."""

    def __init__(self, app: Any) -> None:
        self._client = httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url="http://test"
        )

    def request(self, method: str, path: str, **kwargs: Any) -> httpx2.Response:
        async def send() -> httpx2.Response:
            return await self._client.request(method, path, **kwargs)

        return asyncio.run(send())

    def get(self, path: str, **kw: Any) -> httpx2.Response:
        return self.request("GET", path, **kw)

    def post(self, path: str, **kw: Any) -> httpx2.Response:
        return self.request("POST", path, **kw)

    def login(self, username: str, password: str = PASSWORD) -> httpx2.Response:
        return self.post(
            "/api/auth/login", json={"username": username, "password": password}
        )


@pytest.fixture
def store() -> FakeUserStore:
    s = FakeUserStore()
    s.create("alice", "customer", auth.hash_password(PASSWORD))
    return s


def make_app(
    store: FakeUserStore,
    runs: RunStore | None = None,
    pipeline: Pipeline | None = None,
    **settings: Any,
) -> Any:
    settings.setdefault("auth_secret", SECRET)
    return create_app(Settings(**settings), users=store, runs=runs, pipeline=pipeline)


@pytest.fixture
def client(store: FakeUserStore) -> Client:
    return Client(make_app(store))


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("DATABASE_URL", "AUTH_SECRET", "ENV"):
        monkeypatch.delenv(name, raising=False)


def test_me_without_a_cookie_is_401(client: Client) -> None:
    response = client.get("/api/auth/me")
    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}


def test_a_tampered_expired_or_foreign_token_is_401(store: FakeUserStore) -> None:
    good = auth.issue_token(1, SECRET)
    old = auth.issue_token(1, SECRET, now=datetime.now(UTC) - timedelta(hours=9))
    exp = datetime.now(UTC) + timedelta(hours=1)
    forgeries = [
        good[:-2] + ("AA" if not good.endswith("AA") else "BB"),
        old,
        auth.issue_token(1, "o" * 32),
        jwt.encode({"sub": "1", "exp": exp}, "", algorithm="none"),
        "garbage",
    ]
    for token in forgeries:
        c = Client(make_app(store))
        c._client.cookies.set("session", token)
        assert c.get("/api/auth/me").status_code == 401


def test_a_token_for_a_deleted_user_is_401(client: Client) -> None:
    token = auth.issue_token(999, SECRET)
    client._client.cookies.set("session", token)
    assert client.get("/api/auth/me").status_code == 401


@pytest.mark.parametrize(("env", "secure"), [("local", False), ("homelab", True)])
def test_login_sets_an_httponly_lax_cookie_valid_for_8_hours(
    store: FakeUserStore, env: str, secure: bool
) -> None:
    response = Client(make_app(store, env=env)).login("alice")
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("session=")
    assert "Max-Age=28800" in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie
    assert "Path=/" in cookie
    assert ("Secure" in cookie) is secure


def test_login_then_me_returns_username_and_role(client: Client) -> None:
    assert client.login("alice").json() == {"username": "alice", "role": "customer"}
    assert client.get("/api/auth/me").json() == {
        "username": "alice",
        "role": "customer",
    }


def test_wrong_password_unknown_user_and_disabled_user_get_the_same_401(
    store: FakeUserStore,
) -> None:
    bob = store.create("bobby", "customer", auth.hash_password(PASSWORD))
    store.update(bob.id, disabled=True)
    responses = [
        Client(make_app(store)).login("alice", "wrong password"),
        Client(make_app(store)).login("nobody"),
        Client(make_app(store)).login("bobby"),
    ]
    assert {r.status_code for r in responses} == {401}
    assert all(r.json() == BAD for r in responses)
    assert all("set-cookie" not in r.headers for r in responses)


def test_username_is_case_and_padding_insensitive(client: Client) -> None:
    assert client.login("  ALICE ").json()["username"] == "alice"


def test_unknown_username_still_runs_a_password_verification(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str | None] = []
    real = auth.verify_password

    def spy(password: str, password_hash: str | None) -> bool:
        calls.append(password_hash)
        return real(password, password_hash)

    monkeypatch.setattr("copilot.routes.auth.verify_password", spy)
    assert client.login("nobody").status_code == 401
    assert calls == [None]


def test_empty_and_oversized_passwords_are_422_and_never_hashed(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    def spy(password: str, password_hash: str | None) -> bool:
        calls.append(password)
        return False

    monkeypatch.setattr("copilot.routes.auth.verify_password", spy)
    assert client.login("alice", "").status_code == 422
    assert client.login("alice", "x" * 1025).status_code == 422
    assert calls == []


def test_a_non_json_login_body_is_422(client: Client) -> None:
    response = client.post("/api/auth/login", content=b"username=alice&password=x")
    assert response.status_code == 422


def test_a_role_change_and_a_disable_apply_on_the_next_request_with_the_same_cookie(
    store: FakeUserStore, client: Client
) -> None:
    client.login("alice")
    store.update(1, role="admin")
    assert client.get("/api/auth/me").json()["role"] == "admin"
    store.update(1, disabled=True)
    assert client.get("/api/auth/me").status_code == 401


def test_logout_clears_the_cookie(client: Client) -> None:
    client.login("alice")
    response = client.post("/api/auth/logout", json={})
    assert response.status_code == 204
    assert "Max-Age=0" in response.headers["set-cookie"]
    assert client.get("/api/auth/me").status_code == 401


def test_logout_without_a_json_body_is_422_and_keeps_the_cookie(
    client: Client,
) -> None:
    client.login("alice")
    for kw in ({"data": {"x": "1"}}, {}):
        response = client.post("/api/auth/logout", **kw)
        assert response.status_code == 422
        assert "set-cookie" not in response.headers
    assert client.get("/api/auth/me").status_code == 200


def test_login_without_auth_secret_is_503(store: FakeUserStore) -> None:
    app = create_app(Settings(auth_secret=None), users=store)
    assert Client(app).login("alice").status_code == 503


def test_no_log_line_or_response_body_holds_the_password_or_the_token(
    client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    bodies = [client.login("alice", "wrong password").text]
    ok = client.login("alice")
    token = ok.cookies["session"]
    bodies.append(ok.text)
    bodies.append(client.get("/api/auth/me").text)
    logged = caplog.text
    for secret in (PASSWORD, "wrong password", token):
        assert secret not in logged
        assert all(secret not in body for body in bodies)


def test_require_role_allows_only_the_listed_roles(
    store: FakeUserStore, tmp_path: Any
) -> None:
    # A missing page directory keeps the "/" mount from answering the probe.
    app = create_app(
        Settings(auth_secret=SecretStr(SECRET)), tmp_path / "none", users=store
    )
    # The guard is itself a dependency-taking function, so it serves as a route.
    app.add_api_route(
        "/probe", require_role("customer"), methods=["GET"], response_model=None
    )

    roles: list[tuple[str, Role]] = [("revie", "reviewer"), ("admin1", "admin")]
    for username, role in roles:
        store.create(username, role, auth.hash_password(PASSWORD))
    for username, status in (("alice", 200), ("revie", 403), ("admin1", 403)):
        c = Client(app)
        assert c.login(username).status_code == 200
        response = c.get("/probe")
        assert response.status_code == status
        if status == 403:
            assert response.json() == {"detail": "Forbidden"}


def _depends_on(dependant: Any, target: Callable[..., User]) -> bool:
    return any(
        d.call is target or _depends_on(d, target) for d in dependant.dependencies
    )


def _api_routes(app: Any) -> Iterator[Any]:
    """Yield every route with a ``dependant``, looking inside included routers.

    ``effective_route_contexts`` is a semi-private FastAPI API; revisit on upgrade.
    """
    for route in app.routes:
        if hasattr(route, "effective_route_contexts"):
            yield from route.effective_route_contexts()
        elif hasattr(route, "dependant"):
            yield route


def test_every_api_route_requires_login_except_login(store: FakeUserStore) -> None:
    # The walk below skips mounted sub-apps, so none may sit under /api.
    assert not [
        r
        for r in make_app(store).routes
        if type(r).__name__ == "Mount" and r.path.startswith("/api")
    ]
    open_paths = {"/api/auth/login", "/api", "/api/{path:path}"}
    checked = [
        r
        for r in _api_routes(make_app(store))
        if r.path.startswith("/api") and r.path not in open_paths
    ]
    assert {r.path for r in checked} >= {"/api/auth/me", "/api/auth/logout"}
    for route in checked:
        assert _depends_on(route.dependant, current_user), route.path


def test_the_app_refuses_to_start_without_a_valid_auth_secret(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    def start(app: Any) -> None:
        async def run() -> None:
            async with app.router.lifespan_context(app):
                pass

        asyncio.run(run())

    with pytest.raises(RuntimeError, match="AUTH_SECRET must be set"):
        start(create_app(Settings(auth_secret=None)))

    # The validation error text embeds the rejected value; it must not leak.
    short = "shortsecret-" + "z" * 19
    monkeypatch.setenv("AUTH_SECRET", short)
    caplog.set_level(logging.DEBUG)
    with pytest.raises(RuntimeError, match="AUTH_SECRET must be set") as info:
        start(create_app())
    assert short not in str(info.value)
    assert short not in caplog.text
    assert info.value.__cause__ is None
    assert info.value.__suppress_context__

    monkeypatch.setenv("AUTH_SECRET", "s" * 32)
    start(create_app())


def test_a_startup_refused_for_another_setting_names_it_without_any_value(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "goodsecret-" + "q" * 30
    monkeypatch.setenv("AUTH_SECRET", secret)
    monkeypatch.setenv("ASKS_PER_HOUR", "0")
    app = create_app()

    async def start() -> None:
        async with app.router.lifespan_context(app):
            pass

    with pytest.raises(RuntimeError, match="invalid settings: asks_per_hour") as info:
        asyncio.run(start())
    assert "AUTH_SECRET" not in str(info.value)
    assert secret not in str(info.value) + caplog.text
    assert info.value.__cause__ is None
    assert info.value.__context__ is None


def test_health_checks_and_the_page_need_no_login(
    store: FakeUserStore, tmp_path: Any
) -> None:
    (tmp_path / "index.html").write_text("<h1>page</h1>")
    c = Client(
        create_app(Settings(auth_secret=SecretStr(SECRET)), tmp_path, users=store)
    )
    assert c.get("/healthz").status_code == 200
    assert c.get("/readyz").status_code == 503
    assert c.get("/").status_code == 200
    assert c.get("/api/nothing").status_code == 404


@pytest.mark.parametrize("password", ["", "x" * 1025, "p" * 1_000_000])
def test_a_422_never_echoes_the_rejected_input(client: Client, password: str) -> None:
    response = client.login("alice", password)
    assert response.status_code == 422
    assert len(response.text) < 500
    if password:
        assert password not in response.text
    assert all(
        set(item) <= {"loc", "msg", "type"} for item in response.json()["detail"]
    )


def test_a_nul_in_the_username_is_422_not_500(client: Client) -> None:
    assert client.login("a\x00b").status_code == 422
