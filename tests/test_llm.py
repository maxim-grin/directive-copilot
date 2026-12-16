"""The model adapters: the fakes, and the HTTP clients' settings and requests."""

import json
import math
import threading
import traceback
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from copilot.llm import (
    EmbeddingError,
    FakeChatModel,
    FakeEmbedder,
    OpenAIEmbedder,
    get_chat_model,
    get_embedder,
)
from copilot.settings import Settings

# Named, so a traceback quoting a test line does not itself hold the value.
SECRET = "sk-secret"


@dataclass
class Gateway:
    """What the stub gateway replies with, and what it was sent."""

    url: str = ""
    status: int = 200
    body: bytes = b""
    location: str | None = None
    silent: bool = False
    length: int | None = None
    hangs: bool = False
    release: threading.Event = field(default_factory=threading.Event)
    requests: list[tuple[str, str | None, bytes]] = field(default_factory=list)

    def reply(self, *vectors: tuple[int, list[float]]) -> None:
        data = [{"index": index, "embedding": vector} for index, vector in vectors]
        self.body = json.dumps({"data": data}).encode()


@pytest.fixture
def gateway() -> Iterator[Gateway]:
    stub = Gateway()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            stub.requests.append((self.path, self.headers["Authorization"], body))
            if stub.silent:
                stub.release.wait(10)
                return
            self.send_response(stub.status)
            if stub.location:
                self.send_header("Location", stub.location)
                stub.status, stub.location = 200, None
            length = len(stub.body) if stub.length is None else stub.length
            self.send_header("Content-Length", str(length))
            self.end_headers()
            self.wfile.write(stub.body)
            if stub.hangs:
                stub.release.wait(10)

        # A followed 302 arrives as a GET.
        do_GET = do_POST

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, args=(0.01,))
    thread.start()
    stub.url = f"http://127.0.0.1:{server.server_port}"
    try:
        yield stub
    finally:
        stub.release.set()
        server.shutdown()
        server.server_close()
        thread.join()


def client(url: str, key: str = "k", timeout: float = 5) -> OpenAIEmbedder:
    return OpenAIEmbedder(url, key, "embed", dim=2, timeout=timeout)


def cosine(left: list[float], right: list[float]) -> float:
    # Both are unit vectors, so the dot product is the cosine.
    return sum(a * b for a, b in zip(left, right, strict=True))


def test_fake_vectors_are_deterministic_and_sized() -> None:
    first, second = FakeEmbedder(8).embed(["flare limits", "flare limits"])
    assert first == second
    assert len(first) == 8


def test_fake_words_ignore_case_and_punctuation() -> None:
    plain, punctuated = FakeEmbedder(768).embed(["noise limits", "Noise, limits."])
    assert plain == punctuated


def test_fake_vectors_are_closer_for_shared_words() -> None:
    query, near, far = FakeEmbedder(768).embed(
        ["flare noise limits", "noise limits", "truck weigh scale"]
    )
    assert cosine(query, near) > cosine(query, far)


def test_fake_vector_of_empty_text_is_not_zero() -> None:
    [vector] = FakeEmbedder(8).embed([""])
    assert math.hypot(*vector) == 1


def test_request_goes_to_the_alias_with_the_key(gateway: Gateway) -> None:
    gateway.reply((0, [1.0, 0.0]), (1, [0.0, 1.0]))
    client(gateway.url + "/").embed(["a", "b"])
    [(path, authorization, body)] = gateway.requests
    assert path == "/v1/embeddings"
    assert authorization == "Bearer k"
    assert json.loads(body) == {"model": "embed", "input": ["a", "b"]}


def test_no_texts_need_no_request(gateway: Gateway) -> None:
    assert client(gateway.url).embed([]) == []
    assert gateway.requests == []


def test_vectors_follow_the_reply_index(gateway: Gateway) -> None:
    gateway.reply((1, [0.0, 1.0]), (0, [1.0, 0.0]))
    assert client(gateway.url).embed(["a", "b"]) == [[1.0, 0.0], [0.0, 1.0]]


@pytest.mark.parametrize(
    "vectors",
    [
        [(0, [1.0, 0.0])],
        [(0, [1.0, 0.0]), (1, [1.0, 0.0]), (2, [1.0, 0.0])],
        [(0, [1.0, 0.0]), (0, [0.0, 1.0])],
        [(0, [1.0, 0.0]), (1, [1.0])],
    ],
    ids=["too few", "too many", "repeated index", "wrong dimension"],
)
def test_wrong_count_or_dimension_is_an_error(
    gateway: Gateway, vectors: list[tuple[int, list[float]]]
) -> None:
    gateway.reply(*vectors)
    with pytest.raises(EmbeddingError):
        client(gateway.url).embed(["a", "b"])


def test_http_error_names_the_status_without_the_key(gateway: Gateway) -> None:
    gateway.status = 500
    gateway.body = b"bad key sk-secret"
    with pytest.raises(EmbeddingError) as caught:
        client(gateway.url, key="sk-secret").embed(["a"])
    assert "500" in str(caught.value)
    assert "sk-secret" not in str(caught.value)


def test_http_error_says_what_the_gateway_said(gateway: Gateway) -> None:
    gateway.status = 400
    gateway.body = b'{"error": "input length exceeds\nthe context length"}'
    with pytest.raises(EmbeddingError) as caught:
        client(gateway.url).embed(["a"])
    assert str(caught.value) == (
        'embedding request failed: HTTP 400: {"error": "input length exceeds'
        ' the context length"}'
    )


def test_a_long_error_body_is_cut_after_the_key_is_replaced(gateway: Gateway) -> None:
    # Cutting first would leave the start of a key that straddles the limit.
    gateway.status = 500
    gateway.body = ("x" * 495 + SECRET + "y" * 5000).encode()
    with pytest.raises(EmbeddingError) as caught:
        client(gateway.url, key=SECRET).embed(["a"])
    trace = "".join(traceback.format_exception(caught.value))
    assert "sk-" not in trace
    assert len(str(caught.value)) < 560
    assert "x" * 495 in str(caught.value)


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_keys_error_body_is_left_out(gateway: Gateway, status: int) -> None:
    # The gateway may echo the key masked, which replacing the key would miss.
    gateway.status = status
    gateway.body = b"Received API Key = sk-...cret"
    with pytest.raises(EmbeddingError) as caught:
        client(gateway.url, key=SECRET).embed(["a"])
    assert str(caught.value) == f"embedding request failed: HTTP {status}"


def test_a_refused_request_keeps_its_status(gateway: Gateway) -> None:
    gateway.status = 402
    with pytest.raises(EmbeddingError) as caught:
        client(gateway.url).embed(["a"])
    assert caught.value.status_code == 402


@pytest.mark.parametrize("hangs", [False, True], ids=["cut short", "stalls"])
def test_an_error_body_that_cannot_be_read_still_names_the_status(
    gateway: Gateway, hangs: bool
) -> None:
    gateway.status, gateway.body = 500, b"half"
    gateway.length, gateway.hangs = 100, hangs
    with pytest.raises(EmbeddingError, match="HTTP 500"):
        client(gateway.url, timeout=0.2).embed(["a"])


def test_unsendable_key_never_reaches_the_traceback(gateway: Gateway) -> None:
    # A Secret saved with a trailing newline makes http.client quote the header.
    with pytest.raises(EmbeddingError) as caught:
        client(gateway.url, key=SECRET + "\n").embed(["a"])
    trace = "".join(traceback.format_exception(caught.value))
    assert SECRET not in trace


def test_redirect_does_not_carry_the_key(gateway: Gateway) -> None:
    gateway.status, gateway.location = 302, "/elsewhere"
    gateway.reply((0, [1.0, 0.0]))
    client(gateway.url).embed(["a"])
    assert [sent[1] for sent in gateway.requests] == ["Bearer k", None]


@pytest.mark.parametrize(
    "body",
    [
        b"<html>",
        b"\xff",
        b"[]",
        b"{}",
        b'{"data": [{"embedding": [1, 0]}]}',
        b'{"data": [{"index": 0, "embedding": [null, 0]}]}',
    ],
)
def test_non_json_or_misshapen_reply_is_an_error(gateway: Gateway, body: bytes) -> None:
    gateway.body = body
    with pytest.raises(EmbeddingError):
        client(gateway.url).embed(["a"])


@pytest.mark.parametrize("url", ["http://127.0.0.1:1", "litellm", "litellm:4000"])
def test_unreachable_gateway_is_an_error(url: str) -> None:
    with pytest.raises(EmbeddingError):
        client(url).embed(["a"])


def test_silent_gateway_times_out(gateway: Gateway) -> None:
    gateway.silent = True
    with pytest.raises(EmbeddingError):
        client(gateway.url, timeout=0.2).embed(["a"])


# Someone waits on a query: a caller that says nothing must not wait minutes.
def test_a_caller_that_asks_for_no_timeout_gives_up_after_30_seconds() -> None:
    settings = Settings(llm_base_url="http://litellm:4000", llm_api_key=SecretStr("k"))
    embedder = get_embedder(settings)
    assert isinstance(embedder, OpenAIEmbedder)
    assert embedder.timeout == 30
    patient = get_embedder(settings, timeout=600)
    assert isinstance(patient, OpenAIEmbedder)
    assert patient.timeout == 600


def test_get_embedder_names_the_missing_variable() -> None:
    with pytest.raises(ValueError, match="LLM_BASE_URL"):
        get_embedder(
            Settings(
                llm_provider="openai_compatible",
                llm_base_url=None,
                llm_api_key=SecretStr("k"),
            )
        )
    for key in (None, SecretStr("")):
        with pytest.raises(ValueError, match="LLM_API_KEY"):
            get_embedder(
                Settings(
                    llm_provider="openai_compatible",
                    llm_base_url="http://litellm:4000",
                    llm_api_key=key,
                )
            )
    fake = get_embedder(
        Settings(llm_provider="fake", llm_base_url=None, llm_api_key=None)
    )
    assert isinstance(fake, FakeEmbedder)


def test_get_embedder_builds_the_client_from_the_settings(gateway: Gateway) -> None:
    gateway.reply((0, [1.0, 0.0]))
    embedder = get_embedder(
        Settings(
            llm_provider="openai_compatible",
            llm_base_url=gateway.url,
            llm_api_key=SecretStr("k"),
            embed_model="other-alias",
            embed_dim=2,
        )
    )
    assert embedder.embed(["a"]) == [[1.0, 0.0]]
    [(_, authorization, body)] = gateway.requests
    assert authorization == "Bearer k"
    assert json.loads(body)["model"] == "other-alias"


def test_chat_model_calls_the_gateway_alias_with_a_60s_timeout_and_no_retries() -> None:
    model = get_chat_model(
        Settings(
            llm_provider="openai_compatible",
            llm_base_url="http://gw:4000/",
            llm_api_key=SecretStr("k"),
            chat_model="chat",
        )
    )
    assert isinstance(model, ChatOpenAI)
    assert model.model_name == "chat"
    assert model.openai_api_base == "http://gw:4000/v1"
    assert model.request_timeout == 60.0
    assert model.max_retries == 0


def test_a_chat_request_caps_the_output_at_4000_tokens(gateway: Gateway) -> None:
    message = {"role": "assistant", "content": "ok"}
    choice = {"index": 0, "finish_reason": "stop", "message": message}
    gateway.body = json.dumps(
        {"id": "1", "object": "chat.completion", "created": 0, "model": "chat"}
        | {"choices": [choice]}
    ).encode()
    settings = Settings(
        llm_provider="openai_compatible",
        llm_base_url=gateway.url,
        llm_api_key=SecretStr("k"),
    )
    get_chat_model(settings).invoke("hi")
    [(_, _, body)] = gateway.requests
    sent = json.loads(body)
    assert sent["max_completion_tokens"] == 4000
    assert "max_tokens" not in sent


@pytest.mark.parametrize(
    ("url", "key", "variable"),
    [
        (None, SecretStr("k"), "LLM_BASE_URL"),
        ("http://gw:4000", None, "LLM_API_KEY"),
        ("http://gw:4000", SecretStr(""), "LLM_API_KEY"),
    ],
)
def test_chat_model_names_the_missing_variable(
    url: str | None, key: SecretStr | None, variable: str
) -> None:
    settings = Settings(
        llm_provider="openai_compatible", llm_base_url=url, llm_api_key=key
    )
    with pytest.raises(ValueError, match=variable):
        get_chat_model(settings)


def test_fake_provider_returns_the_fake_chat_model() -> None:
    settings = Settings(llm_provider="fake", llm_base_url=None, llm_api_key=None)
    assert isinstance(get_chat_model(settings), FakeChatModel)


def ask_structured(model: FakeChatModel, question: str) -> dict[str, Any]:
    structured = model.with_structured_output(
        {"title": "Draft"}, method="json_schema", include_raw=True, strict=True
    )
    result = structured.invoke(
        [SystemMessage("Cite [chunk 1]."), HumanMessage(question)]
    )
    assert isinstance(result, dict)
    return result


def test_the_fake_chat_model_cites_the_first_chunk_of_the_question() -> None:
    header = "[chunk 7] Directive 060, section 2.1 Notification"
    text = "Operators must notify the AER 24 hours before planned flaring."
    other = "[chunk 9] Directive 060, section 2.2 Other\nOther text."
    result = ask_structured(
        FakeChatModel(), f"{header}\n{text}\n\n{other}\n\nQuestion: How much notice?"
    )
    assert result["parsing_error"] is None
    assert result["parsed"]["answerable"] is True
    assert result["parsed"]["answer"]
    [citation] = result["parsed"]["citations"]
    assert citation == {"chunk_id": 7, "quote": text[:40]}
    assert citation["quote"] in text
    assert citation["quote"] not in header
    assert result["raw"].usage_metadata["input_tokens"] == 10
    assert result["raw"].usage_metadata["output_tokens"] == 5
    assert result["raw"].response_metadata["model_name"] == "fake"


@pytest.mark.parametrize("reply", ["not json", ""])
def test_the_fake_chat_model_reports_an_unparsable_reply(reply: str) -> None:
    result = ask_structured(FakeChatModel(replies=[reply]), "[chunk 1] Text.")
    assert result["parsed"] is None
    assert isinstance(result["parsing_error"], ValueError)
    assert result["raw"].content == reply


def test_the_fake_chat_model_gives_its_replies_in_order_then_drafts() -> None:
    model = FakeChatModel(replies=['{"n": 1}', '{"n": 2}'])
    question = "[chunk 3] Directive 060, section 1 Scope\nText.\n\nQuestion: Why?"
    parsed = [ask_structured(model, question)["parsed"] for _ in range(3)]
    assert parsed[:2] == [{"n": 1}, {"n": 2}]
    assert parsed[2]["citations"] == [{"chunk_id": 3, "quote": "Text."}]


@pytest.mark.parametrize("tail", ["\n", " ", "é"])
def test_chat_model_refuses_a_key_that_cannot_be_sent_without_quoting_it(
    tail: str,
) -> None:
    # A Secret saved with a trailing newline ends up quoted in the client's traceback.
    settings = Settings(
        llm_provider="openai_compatible",
        llm_base_url="http://gw:4000",
        llm_api_key=SecretStr(SECRET + tail),
    )
    with pytest.raises(ValueError, match="LLM_API_KEY") as caught:
        get_chat_model(settings)
    assert SECRET not in "".join(traceback.format_exception(caught.value))
