"""Models, reached only through the LiteLLM gateway's aliases."""

import hashlib
import json
import math
import re
import urllib.error
import urllib.request
from collections.abc import Sequence
from http.client import HTTPException
from typing import Protocol

from copilot.settings import Settings

# Enough for a gateway's reason without burying the log in an echoed input.
ERROR_BODY_LIMIT = 500
# Someone is waiting on a query, so a hung or busy gateway must be told early.
QUERY_TIMEOUT_S = 30.0


class EmbeddingError(Exception):
    """The texts could not be embedded; the message never holds the API key."""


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
                f"embedding request failed: HTTP {error.code}{detail}"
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


def get_embedder(settings: Settings, timeout: float = QUERY_TIMEOUT_S) -> Embedder:
    """Return the embedder ``LLM_PROVIDER`` names.

    ``timeout`` is how long the gateway may stay silent, in seconds. Raises
    ``ValueError`` naming the variable if ``openai_compatible`` lacks one.
    """
    if settings.llm_provider == "fake":
        return FakeEmbedder(settings.embed_dim)
    if not settings.llm_base_url:
        raise ValueError("LLM_BASE_URL is not set")
    if not settings.llm_api_key:
        raise ValueError("LLM_API_KEY is not set")
    return OpenAIEmbedder(
        settings.llm_base_url,
        settings.llm_api_key.get_secret_value(),
        settings.embed_model,
        settings.embed_dim,
        timeout,
    )
