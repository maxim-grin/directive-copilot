"""Health checks and static page serving."""

import asyncio
import logging
import socket
import struct
import threading
import time
import tomllib
from collections.abc import Iterator
from pathlib import Path

import httpx2
import pytest

from copilot import api
from copilot.api import create_app, project_version
from copilot.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "0ddba11cafe"
INDEX = "<h1>Directive Copilot</h1>"


def url_for(port: int | str) -> str:
    return f"postgresql+psycopg://copilot:{PASSWORD}@127.0.0.1:{port}/copilot"


def fetch(
    path: str,
    database_url: str | None = None,
    static_dir: Path | None = None,
    method: str = "GET",
) -> httpx2.Response:
    """Send one request to a fresh app, in process."""
    # No database URL leaves settings to the app, which then reads the environment.
    settings = Settings(database_url=database_url) if database_url else None
    transport = httpx2.ASGITransport(app=create_app(settings, static_dir))

    async def send() -> httpx2.Response:
        async with httpx2.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            return await client.request(method, path)

    return asyncio.run(send())


@pytest.fixture(autouse=True)
def no_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    """A built page, with a file next to it that must stay private."""
    (tmp_path / "secret.txt").write_text("secret")
    built = tmp_path / "dist"
    (built / "assets").mkdir(parents=True)
    (built / "index.html").write_text(INDEX)
    (built / "assets" / "app.js").write_text("console.log(1)")
    return built


@pytest.fixture
def silent_port() -> Iterator[int]:
    """A port that accepts TCP connections and never sends a byte."""
    with socket.create_server(("127.0.0.1", 0)) as server:
        yield server.getsockname()[1]


@pytest.fixture
def mute_after_login_port() -> Iterator[int]:
    """A fake Postgres that completes the login, then ignores every query."""
    server = socket.create_server(("127.0.0.1", 0))
    accepted: list[socket.socket] = []

    def message(kind: bytes, body: bytes) -> bytes:
        return kind + struct.pack("!I", len(body) + 4) + body

    def serve() -> None:
        conn, _ = server.accept()
        accepted.append(conn)
        # 80877103 and 80877104 ask for TLS and GSS encryption: refuse both.
        while conn.recv(1024)[4:8] in (
            struct.pack("!I", 80877103),
            struct.pack("!I", 80877104),
        ):
            conn.sendall(b"N")
        conn.sendall(
            message(b"R", struct.pack("!I", 0))
            + message(b"S", b"client_encoding\x00UTF8\x00")
            + message(b"Z", b"I")
        )

    threading.Thread(target=serve, daemon=True).start()
    yield server.getsockname()[1]
    # Hanging up releases the check that is still waiting for an answer.
    for conn in accepted:
        conn.shutdown(socket.SHUT_RDWR)
        conn.close()
    server.close()


def assert_unavailable_within_five_seconds(port: int) -> None:
    started = time.monotonic()
    response = fetch("/readyz", url_for(port))
    assert time.monotonic() - started < 5
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}


def test_healthz_is_ok_without_a_database_url() -> None:
    response = fetch("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": project_version()}


def test_healthz_version_equals_the_version_in_pyproject() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert fetch("/healthz").json()["version"] == pyproject["project"]["version"]


def test_the_app_does_not_start_without_pyproject(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(api, "PYPROJECT", tmp_path / "pyproject.toml")
    with pytest.raises(OSError):
        create_app()


def test_readyz_is_503_when_the_database_refuses_connections() -> None:
    response = fetch("/readyz", url_for(1))
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}


def test_readyz_is_503_within_five_seconds_when_the_database_never_answers(
    silent_port: int,
) -> None:
    assert_unavailable_within_five_seconds(silent_port)


def test_readyz_is_503_within_five_seconds_when_a_query_is_never_answered(
    mute_after_login_port: int,
) -> None:
    assert_unavailable_within_five_seconds(mute_after_login_port)


def test_readyz_is_503_without_a_database_url() -> None:
    response = fetch("/readyz")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}


# An unparsable port makes the URL parser quote parts of the URL in its error.
@pytest.mark.parametrize("url", [url_for(1), url_for(f"{PASSWORD}x")])
def test_readyz_log_does_not_contain_the_password(
    url: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        assert fetch("/readyz", url).status_code == 503
    assert "database not ready" in caplog.text
    assert PASSWORD not in caplog.text


def test_deep_link_serves_index_html(dist: Path) -> None:
    response = fetch("/runs/1", static_dir=dist)
    assert response.status_code == 200
    assert response.text == INDEX


def test_built_files_are_served_as_themselves(dist: Path) -> None:
    assert fetch("/", static_dir=dist).text == INDEX
    assert fetch("/assets/app.js", static_dir=dist).text == "console.log(1)"


# A cached index.html names the scripts of a release that may be gone.
@pytest.mark.parametrize("path", ["/", "/runs/1", "/index.html"])
def test_index_html_must_be_revalidated_before_reuse(path: str, dist: Path) -> None:
    response = fetch(path, static_dir=dist)
    assert response.text == INDEX
    assert response.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize("path", ["/assets/gone.js", "/assets/gone/chunk.css"])
def test_missing_asset_is_404_not_the_page(path: str, dist: Path) -> None:
    response = fetch(path, static_dir=dist)
    assert response.status_code == 404
    assert response.text != INDEX


@pytest.mark.parametrize("path", ["/api", "/api/", "/api/nope", "/api/nope/1"])
def test_unknown_api_path_is_json_404_not_the_page(path: str, dist: Path) -> None:
    for method in ("GET", "POST"):
        response = fetch(path, static_dir=dist, method=method)
        assert response.status_code == 404
        assert response.json() == {"detail": "Not Found"}


@pytest.mark.parametrize(
    "path",
    ["/..%2fsecret.txt", "/%2e%2e/secret.txt", "/%2fetc/hostname", "/%00"],
)
def test_path_outside_the_static_directory_is_never_served(
    path: str, dist: Path
) -> None:
    response = fetch(path, static_dir=dist)
    assert response.status_code == 200
    assert response.text == INDEX


def test_app_starts_without_a_built_page(tmp_path: Path) -> None:
    absent = tmp_path / "dist"
    assert fetch("/", static_dir=absent).status_code == 404
    assert fetch("/healthz", static_dir=absent).status_code == 200
