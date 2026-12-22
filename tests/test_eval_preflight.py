"""What must hold before an eval run may spend money."""

import json
import threading
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from sqlalchemy import make_url

from copilot.evals.cases import Case
from copilot.evals.preflight import (
    Corpus,
    Document,
    PreflightError,
    check_settings,
    check_targets,
    corpus,
    priced,
    read_only_url,
    real_models,
)
from copilot.settings import Settings
from copilot.usage import Price

KEY = "secret-key-123"
READ_ONLY = "-c default_transaction_read_only=on"


def settings(**changes: Any) -> Settings:
    values: dict[str, Any] = {
        "database_url": "postgresql+psycopg://u:p@db/copilot",
        "llm_base_url": "http://gateway.invalid",
        "llm_api_key": KEY,
        "chat_model": "chat",
        "embed_model_name": "nomic",
    }
    return Settings(**values | changes)


def test_the_homelab_settings_are_accepted() -> None:
    check_settings(settings())


@pytest.mark.parametrize(
    ("changes", "named"),
    [
        ({"llm_provider": "fake"}, "LLM_PROVIDER"),
        ({"judge": "fake"}, "JUDGE"),
        ({"chat_model": "chat-dev"}, "CHAT_MODEL"),
        ({"judge_model": "chat-dev"}, "JUDGE_MODEL"),
        ({"database_url": None}, "DATABASE_URL"),
        ({"llm_base_url": None}, "LLM_BASE_URL"),
        ({"llm_api_key": None}, "LLM_API_KEY"),
        ({"embed_model_name": None}, "EMBED_MODEL_NAME"),
    ],
)
def test_a_setting_that_would_spoil_the_run_is_named(
    changes: dict[str, Any], named: str
) -> None:
    with pytest.raises(PreflightError, match=rf"^{named} "):
        check_settings(settings(**changes))


def test_the_database_url_becomes_read_only() -> None:
    url = make_url(read_only_url("postgresql+psycopg://u:p%40w@db:5433/copilot"))
    assert (url.password, url.port, url.database) == ("p@w", 5433, "copilot")
    assert url.query["options"] == READ_ONLY


def test_options_already_in_the_url_are_kept() -> None:
    url = make_url(
        read_only_url("postgresql://db/x?options=-c%20work_mem%3D1MB&sslmode=require")
    )
    # Last, so that it wins over an earlier setting of the same name.
    assert url.query["options"] == f"-c work_mem=1MB {READ_ONLY}"
    assert url.query["sslmode"] == "require"


def test_an_unreadable_url_is_refused_without_quoting_it() -> None:
    with pytest.raises(PreflightError, match="DATABASE_URL") as caught:
        read_only_url("postgresql://u:pass-word@db:pass-word/x")
    assert "pass-word" not in str(caught.value)


def test_a_password_read_as_a_host_is_not_quoted() -> None:
    # An unescaped "@" ends the password early, so the driver quotes its rest.
    url = "postgresql+psycopg://u:Sup3r@127.0.0.1:1/Word@db/copilot"
    with pytest.raises(PreflightError, match="more than one '@'") as caught:
        corpus(url, "nomic")
    assert "Word" not in str(caught.value)


class Gateway(ThreadingHTTPServer):
    """Answers ``/model/info`` with ``body`` and remembers each request."""

    body: bytes = b""
    status = 200
    location: str | None = None
    seen: list[tuple[str, str | None]]


class Handler(BaseHTTPRequestHandler):
    server: Gateway

    def do_GET(self) -> None:
        server = self.server
        server.seen.append((self.path, self.headers.get("Authorization")))
        self.send_response(302 if server.location else server.status)
        if server.location:
            self.send_header("Location", server.location)
            server.location = None
        self.send_header("Content-Length", str(len(server.body)))
        self.end_headers()
        self.wfile.write(server.body)

    def log_message(self, *args: Any) -> None:
        pass


@pytest.fixture
def gateway() -> Iterator[Gateway]:
    server = Gateway(("127.0.0.1", 0), Handler)
    server.seen = []
    threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    ).start()
    yield server
    server.shutdown()
    server.server_close()


def lookup(gateway: Gateway, *aliases: str, key: str = KEY) -> dict[str, str]:
    return real_models(f"http://127.0.0.1:{gateway.server_port}/", key, aliases)


def serve(gateway: Gateway, *models: tuple[str, str]) -> None:
    entries = [{"model_name": a, "litellm_params": {"model": m}} for a, m in models]
    gateway.body = json.dumps({"data": entries}).encode()


def test_each_alias_is_resolved_to_its_real_model(gateway: Gateway) -> None:
    serve(gateway, ("chat", "o/gpt"), ("judge", "o/haiku"), ("other", "x:free"))
    assert lookup(gateway, "chat", "judge", "judge") == {
        "chat": "o/gpt",
        "judge": "o/haiku",
    }
    assert gateway.seen == [("/model/info", f"Bearer {KEY}")]


def test_the_key_does_not_follow_a_redirect(gateway: Gateway) -> None:
    serve(gateway, ("chat", "o/gpt"))
    gateway.location = "/elsewhere"
    lookup(gateway, "chat")
    assert gateway.seen == [("/model/info", f"Bearer {KEY}"), ("/elsewhere", None)]


@pytest.mark.parametrize(
    "models",
    [
        [],
        [("chat", "o/gpt"), ("chat", "o/other")],
        [("chat", "o/gpt:free")],
        [("chat", "openrouter/openrouter/free")],
    ],
    ids=["unknown", "two models", ":free", "/free"],
)
def test_an_alias_that_cannot_be_measured_is_refused(
    gateway: Gateway, models: list[tuple[str, str]]
) -> None:
    serve(gateway, *models)
    with pytest.raises(PreflightError, match="chat"):
        lookup(gateway, "chat")


def test_two_deployments_of_one_model_are_accepted(gateway: Gateway) -> None:
    serve(gateway, ("chat", "o/gpt"), ("chat", "o/gpt"))
    assert lookup(gateway, "chat") == {"chat": "o/gpt"}


@pytest.mark.parametrize("body", [b"<html>", b"[]", b'{"data": [1]}', b'{"data": {}}'])
def test_a_reply_that_is_not_a_model_list_is_refused(
    gateway: Gateway, body: bytes
) -> None:
    gateway.body = body
    with pytest.raises(PreflightError, match="/model/info"):
        lookup(gateway, "chat")


def test_a_refused_key_is_reported_by_status_alone(gateway: Gateway) -> None:
    gateway.status, gateway.body = 401, f"bad key {KEY}".encode()
    with pytest.raises(PreflightError, match="401") as caught:
        lookup(gateway, "chat")
    assert KEY not in str(caught.value)


def test_a_key_that_cannot_be_sent_is_not_quoted(gateway: Gateway) -> None:
    with pytest.raises(PreflightError) as caught:
        lookup(gateway, "chat", key=f"{KEY}\n")
    assert KEY not in str(caught.value)


def test_an_unreachable_gateway_is_refused() -> None:
    with pytest.raises(PreflightError, match="gateway"):
        real_models("http://127.0.0.1:1", KEY, ["chat"])


CORPUS = Corpus(
    {"060": Document(date(2026, 3, 27), 2, 3)},
    {
        ("060", "2.5"): ["Flaring is allowed.", "Over 900 m³ it is not."],
        ("060", "Appendix 2"): ["Field centres"],
    },
)


def case(slug: str, *sections: Any) -> Case:
    return Case.model_validate(
        {
            "slug": slug,
            "level": "curious",
            "question": "Is flaring gas legal?",
            "expected_answer": "Yes.",
            "answerable": True,
            "expected_sections": list(sections),
        }
    )


def test_stored_sections_and_phrases_are_accepted() -> None:
    phrase = {"section": "060 2.5", "contains": "over 900 cubic metres"}
    check_targets([case("a", "060 2.5", phrase, "060 Appendix 2")], CORPUS)


@pytest.mark.parametrize(
    "section",
    [
        "060 2.55",
        "017 2.5",
        "060 Section 2.5",
        "060 2.5.",
        "060 2.5, 060 3.3.1",
        {"section": "060 2.5", "contains": "Over 901 m3"},
        {"section": "060 2.5", "contains": "Field centres"},
        ["060 2.5", "060 2.55"],
    ],
    ids=repr,
)
def test_a_section_no_chunk_has_is_named_with_its_case(section: Any) -> None:
    with pytest.raises(PreflightError, match="typo"):
        check_targets([case("fine", "060 2.5"), case("typo", section)], CORPUS)


def test_every_bad_section_is_named_at_once() -> None:
    with pytest.raises(PreflightError) as caught:
        check_targets([case("one", "060 9"), case("two", "060 8")], CORPUS)
    assert "one: 060 9" in str(caught.value)
    assert "two: 060 8" in str(caught.value)
    assert "\n" not in str(caught.value)


def test_a_price_is_used_only_for_the_model_it_names() -> None:
    prices = {
        "chat": Price(Decimal(1), Decimal(1), "o/gpt"),
        "judge": Price(Decimal(1), Decimal(1), "o/haiku"),
        "nameless": Price(Decimal(1), Decimal(1)),
    }
    models = {"chat": "o/gpt", "judge": "o/other", "nameless": "o/x"}
    assert priced(prices, models) == {"chat": prices["chat"]}
