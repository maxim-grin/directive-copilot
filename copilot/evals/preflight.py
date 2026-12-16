"""What is checked before an eval run spends any money."""

import json
import urllib.error
import urllib.request
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from http.client import HTTPException
from typing import Any

from sqlalchemy import make_url, text

from copilot.db import error_summary, get_engine
from copilot.evals.cases import Case, Target
from copilot.evals.matching import contains
from copilot.settings import Settings
from copilot.usage import Price

TIMEOUT_S = 30.0
# A free router: the model behind it changes, so two runs would not compare.
UNSTABLE = "chat-dev"


class PreflightError(Exception):
    """The run must not start; the message says why and holds no secret."""


@dataclass(frozen=True)
class Document:
    """What is stored of one directive."""

    edition: date
    normalizer_version: int
    chunks: int


@dataclass(frozen=True)
class Corpus:
    """What search can find: a document per directive, chunk texts per section."""

    documents: dict[str, Document]
    sections: dict[tuple[str, str], list[str]]


def check_settings(settings: Settings) -> None:
    """Raise ``PreflightError`` for a missing setting or one no run may use."""
    for name in ("database_url", "llm_base_url", "llm_api_key", "embed_model_name"):
        if not getattr(settings, name):
            raise PreflightError(f"{name.upper()} is not set")
    if settings.llm_provider != "openai_compatible":
        raise PreflightError("LLM_PROVIDER must be openai_compatible")
    if settings.judge != "llm":
        raise PreflightError("JUDGE must be llm")
    for name in ("chat_model", "judge_model"):
        if getattr(settings, name) == UNSTABLE:
            raise PreflightError(f"{name.upper()} must not be {UNSTABLE}")


def read_only_url(url: str) -> str:
    """Return ``url`` with a connection option that makes Postgres refuse writes."""
    try:
        parsed = make_url(url)
    except Exception as error:
        # Its message quotes pieces of the URL, password included.
        summary = error_summary(url, error)
        raise PreflightError(f"DATABASE_URL is invalid: {summary}") from None
    given = parsed.query.get("options", "")
    options = [given] if isinstance(given, str) else [*given]
    options.append("-c default_transaction_read_only=on")
    return parsed.update_query_dict(
        {"options": " ".join(filter(None, options))}
    ).render_as_string(hide_password=False)


def real_models(base_url: str, api_key: str, aliases: Iterable[str]) -> dict[str, str]:
    """Return the model the gateway sends each alias to.

    Raises ``PreflightError`` if the gateway does not say, or if an alias is
    unknown, has several models or is free.
    """
    wanted = sorted(set(aliases))
    found: dict[str, set[str]] = {alias: set() for alias in wanted}
    try:
        request = urllib.request.Request(base_url.rstrip("/") + "/model/info")
        # An ordinary header would follow a redirect to another host.
        request.add_unredirected_header("Authorization", f"Bearer {api_key}")
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            entries = json.loads(response.read())["data"]
        if not isinstance(entries, list):
            raise TypeError
        for entry in entries:
            if entry["model_name"] in found:
                found[entry["model_name"]].add(str(entry["litellm_params"]["model"]))
    except urllib.error.HTTPError as error:
        error.close()
        raise PreflightError(
            f"the gateway refused /model/info: HTTP {error.code}"
        ) from None
    except (OSError, HTTPException) as error:
        raise PreflightError(
            f"the gateway cannot be reached: {type(error).__name__}"
        ) from None
    except (ValueError, KeyError, TypeError) as error:
        # http.client quotes a header it rejects, key included: no text, no cause.
        raise PreflightError(
            f"/model/info request or reply invalid: {type(error).__name__}"
        ) from None
    for alias, models in found.items():
        if not models:
            raise PreflightError(f"the gateway has no alias {alias}")
        if len(models) > 1:
            raise PreflightError(
                f"alias {alias} has several models: {', '.join(sorted(models))}"
            )
        [model] = models
        if model.endswith((":free", "/free")):
            raise PreflightError(f"alias {alias} is a free model: {model}")
    return {alias: model for alias, [model] in found.items()}


def corpus(url: str, embed_model: str) -> Corpus:
    """Return what is stored under ``embed_model``; ``PreflightError`` if nothing.

    ``url`` is as configured; it is read through ``read_only_url``.
    """
    reader = read_only_url(url)
    try:
        with get_engine(reader).connect() as connection:
            rows = connection.execute(
                text(
                    "SELECT d.directive, d.edition_date, d.normalizer_version,"
                    " c.section, c.text"
                    " FROM chunks c JOIN documents d ON d.id = c.document_id"
                    " WHERE c.embed_model = :model ORDER BY d.directive, c.id"
                ),
                {"model": embed_model},
            ).all()
    except Exception as error:
        # Not ``reader``: it has escaped the stray "@" this looks for.
        summary = error_summary(url, error)
        raise PreflightError(f"the database cannot be read: {summary}") from None
    if not rows:
        raise PreflightError(f"no chunk is stored under EMBED_MODEL_NAME {embed_model}")
    documents: dict[str, Document] = {}
    sections: dict[tuple[str, str], list[str]] = {}
    for directive, edition, version, section, chunk in rows:
        before = documents.get(directive)
        documents[directive] = Document(
            edition, version, before.chunks + 1 if before else 1
        )
        sections.setdefault((directive, section), []).append(chunk)
    return Corpus(documents, sections)


def check_targets(cases: Sequence[Case], corpus: Corpus) -> None:
    """Raise ``PreflightError`` naming every expected section no chunk can meet."""
    bad = [
        f"{case.slug}: {_named(target)}"
        for case in cases
        for entry in case.expected_sections
        for target in entry
        if not _stored(target, corpus)
    ]
    if bad:
        # Each would score as a search miss for ever.
        raise PreflightError(f"expected_sections not in any chunk: {'; '.join(bad)}")


def _stored(target: Target, corpus: Corpus) -> bool:
    """Return whether a chunk of the target's section holds its phrase, if any."""
    texts = corpus.sections.get((target.directive, target.section), [])
    if target.contains is None:
        return bool(texts)
    return any(contains(chunk, target.contains) for chunk in texts)


def _named(target: Target) -> str:
    """Return the target as the case file writes it."""
    phrase = f" with {target.contains!r}" if target.contains else ""
    return f"{target.directive} {target.section}{phrase}"


def priced(prices: Mapping[str, Price], models: Mapping[str, Any]) -> dict[str, Price]:
    """Return the prices whose model is the one the gateway really uses.

    Without its price a call's cost is unknown, which is better than wrong.
    """
    return {
        alias: price
        for alias, price in prices.items()
        if alias in models and price.model == models[alias]
    }
