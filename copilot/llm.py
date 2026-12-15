"""Models, reached only through the LiteLLM gateway's aliases."""

import hashlib
import json
import math
import re
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from http.client import HTTPException
from typing import Any, Protocol

from langchain_core.exceptions import OutputParserException
from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableLambda
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field, SecretStr

from copilot.judges.base import Judge
from copilot.judges.fake import FakeJudge
from copilot.judges.llm import LLMJudge
from copilot.settings import Settings
from copilot.usage import Price

# Enough for a gateway's reason without burying the log in an echoed input.
ERROR_BODY_LIMIT = 500
# Someone is waiting on a query, so a hung or busy gateway must be told early.
QUERY_TIMEOUT_S = 30.0
# An answer takes longer than an embedding, but someone is still waiting.
CHAT_TIMEOUT_S = 60.0
# Uncapped, one question can run up the model's maximum, or outlast the timeout
# so the paid call leaves no usage row. Reasoning tokens count against it too.
CHAT_MAX_OUTPUT_TOKENS = 4000
# The judge answers yes or no; reasoning tokens count against this too.
JUDGE_MAX_OUTPUT_TOKENS = 500


class EmbeddingError(Exception):
    """The texts could not be embedded; the message never holds the API key."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        """Keep the HTTP status of a refused request, if it got that far."""
        super().__init__(message)
        self.status_code = status_code


class Embedder(Protocol):
    """Turns texts into vectors; callers add any model-specific prefix."""

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Return one vector per text, in order; raises ``EmbeddingError``."""
        ...


class FakeEmbedder:
    """Offline vectors in which texts that share words are close."""

    def __init__(self, dim: int) -> None:
        """Make vectors of length ``dim``."""
        self.dim = dim

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Return one unit vector per text, the same on every run."""
        return [self._vector(text) for text in texts]

    def _vector(self, text: str) -> list[float]:
        """Return the normalised count of the words hashed into each bucket."""
        vector = [0.0] * self.dim
        # Not hash(): it is salted per process, so stored vectors would not match.
        for word in re.findall(r"\w+", text.lower()):
            digest = hashlib.sha256(word.encode()).digest()
            vector[int.from_bytes(digest) % self.dim] += 1
        # Cosine distance to a zero vector is undefined.
        if not any(vector):
            vector[0] = 1.0
        norm = math.hypot(*vector)
        return [value / norm for value in vector]


class OpenAIEmbedder:
    """Embeds through an OpenAI-compatible ``/v1/embeddings`` endpoint."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        dim: int,
        timeout: float = QUERY_TIMEOUT_S,
    ) -> None:
        """Call ``model`` at ``base_url``, expecting vectors of length ``dim``."""
        self.url = base_url.rstrip("/") + "/v1/embeddings"
        self.api_key = api_key
        self.model = model
        self.dim = dim
        self.timeout = timeout

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Return one vector per text, in order, from a single request.

        No texts means no request. Raises ``EmbeddingError`` if the gateway fails,
        times out, or replies with anything but one ``dim``-long vector per text.
        """
        if not texts:
            return []
        body = json.dumps({"model": self.model, "input": list(texts)}).encode()
        try:
            request = urllib.request.Request(
                self.url, data=body, headers={"Content-Type": "application/json"}
            )
            # An ordinary header would follow a redirect to another host.
            request.add_unredirected_header("Authorization", f"Bearer {self.api_key}")
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                reply = json.loads(response.read())
            rows = sorted(reply["data"], key=lambda row: row["index"])
            indexes = [row["index"] for row in rows]
            vectors = [[float(value) for value in row["embedding"]] for row in rows]
        except urllib.error.HTTPError as error:
            with error:
                detail = self._error_detail(error)
            raise EmbeddingError(
                f"embedding request failed: HTTP {error.code}{detail}", error.code
            ) from None
        except (OSError, HTTPException) as error:
            raise EmbeddingError(f"embedding request failed: {error}") from error
        except (ValueError, KeyError, TypeError) as error:
            # http.client quotes a header it rejects, key included: no text, no cause.
            raise EmbeddingError(
                f"embedding request or reply invalid: {type(error).__name__}"
            ) from None
        if indexes != list(range(len(texts))) or any(
            len(vector) != self.dim for vector in vectors
        ):
            raise EmbeddingError(
                f"expected {len(texts)} vectors of {self.dim} numbers, one per text"
            )
        return vectors

    def _error_detail(self, error: urllib.error.HTTPError) -> str:
        """Return ``": <body>"`` on one line without the key, or ``""``."""
        # A refused key may be echoed masked, which replacing it would miss.
        if error.code in (401, 403):
            return ""
        try:
            body = error.read().decode(errors="replace")
        except (OSError, HTTPException):
            return ""
        # Replace before cutting: a cut through the key would leave its start.
        body = " ".join(body.replace(self.api_key, "***").split())
        return f": {body[:ERROR_BODY_LIMIT]}" if body else ""


def _gateway(settings: Settings) -> tuple[str, str]:
    """Return the gateway's URL and key; ``ValueError`` names a missing one."""
    if not settings.llm_base_url:
        raise ValueError("LLM_BASE_URL is not set")
    if not settings.llm_api_key:
        raise ValueError("LLM_API_KEY is not set")
    return settings.llm_base_url, settings.llm_api_key.get_secret_value()


def get_embedder(settings: Settings, timeout: float = QUERY_TIMEOUT_S) -> Embedder:
    """Return the embedder ``LLM_PROVIDER`` names.

    ``timeout`` is how long the gateway may stay silent, in seconds. Raises
    ``ValueError`` naming the variable if ``openai_compatible`` lacks one.
    """
    if settings.llm_provider == "fake":
        return FakeEmbedder(settings.embed_dim)
    base_url, api_key = _gateway(settings)
    return OpenAIEmbedder(
        base_url,
        api_key,
        settings.embed_model,
        settings.embed_dim,
        timeout,
    )


class FakeChatModel(BaseChatModel):
    """Offline chat model: the given replies in order, then drafts of its own."""

    replies: list[str] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        """Return the name LangChain traces this model by."""
        return "fake"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        """Return the next reply as model ``fake``, using 10 tokens in and 5 out."""
        content = self.replies.pop(0) if self.replies else self._draft(messages)
        message = AIMessage(
            content,
            usage_metadata={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
            response_metadata={"model_name": "fake"},
        )
        return ChatResult(generations=[ChatGeneration(message=message)])

    def _draft(self, messages: list[BaseMessage]) -> str:
        """Return an answer as JSON citing the first chunk the question shows.

        The quote is the first 40 characters of the line under that chunk's
        ``[chunk N]`` header. Raises ``ValueError`` if the last human message has
        no such header with a line under it.
        """
        question = next(
            (str(m.text) for m in reversed(messages) if isinstance(m, HumanMessage)),
            "",
        )
        # The header line is not chunk text: quoting it would cite nothing real.
        chunk = re.search(r"\[chunk (\d+)\].*\n(.+)", question)
        if chunk is None:
            raise ValueError("the fake chat model found no [chunk N] to cite")
        citation = {"chunk_id": int(chunk[1]), "quote": chunk[2][:40]}
        return json.dumps(
            {"answer": "A fake answer.", "citations": [citation], "answerable": True}
        )

    def with_structured_output(
        self,
        schema: dict[str, Any] | type,
        *,
        include_raw: bool = False,
        **kwargs: Any,
    ) -> Runnable[LanguageModelInput, dict[str, Any] | BaseModel]:
        """Return a runnable giving ``raw``, ``parsed`` and ``parsing_error``.

        Always that shape, whatever the arguments; the schema is not enforced.
        """

        def parse(raw: BaseMessage) -> dict[str, Any] | BaseModel:
            """Read the reply as JSON, reporting a failure instead of raising."""
            try:
                parsed, error = json.loads(str(raw.text)), None
            except ValueError as failure:
                parsed, error = None, OutputParserException(str(failure))
            return {"raw": raw, "parsed": parsed, "parsing_error": error}

        return self | RunnableLambda(parse)


def get_chat_model(settings: Settings) -> BaseChatModel:
    """Return the chat model ``LLM_PROVIDER`` names, calling alias ``CHAT_MODEL``.

    Raises ``ValueError`` naming the variable if ``openai_compatible`` lacks one,
    or if the key cannot be sent in a header.
    """
    if settings.llm_provider == "fake":
        return FakeChatModel()
    return _gateway_model(settings, settings.chat_model, CHAT_MAX_OUTPUT_TOKENS)


def _gateway_model(
    settings: Settings, alias: str, max_tokens: int, **kwargs: Any
) -> ChatOpenAI:
    """Return a client for gateway ``alias``; ``ValueError`` if unset or key bad."""
    base_url, api_key = _gateway(settings)
    # The client's traceback quotes a header it cannot send, key included.
    if not re.fullmatch("[!-~]+", api_key):
        raise ValueError("LLM_API_KEY holds a space, newline or non-ASCII character")
    return ChatOpenAI(
        model=alias,
        base_url=base_url.rstrip("/") + "/v1",
        api_key=SecretStr(api_key),
        timeout=CHAT_TIMEOUT_S,
        max_completion_tokens=max_tokens,
        # A retry is a second paid call that no usage row would show.
        max_retries=0,
        **kwargs,
    )


def get_judge(settings: Settings, prices: Mapping[str, Price]) -> Judge:
    """Return the judge ``JUDGE`` names; ``llm`` calls alias ``JUDGE_MODEL``.

    Raises ``ValueError`` as ``get_chat_model`` does if the gateway is unset.
    """
    if settings.judge == "fake":
        return FakeJudge()
    # Low effort: reasoning tokens count against the cap and could leave no reply.
    model = _gateway_model(
        settings,
        settings.judge_model,
        JUDGE_MAX_OUTPUT_TOKENS,
        reasoning_effort="low",
    )
    return LLMJudge(model, prices)
