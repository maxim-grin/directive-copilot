"""The question set: what a case holds and how the file is read."""

import hashlib
import json
import re
from collections.abc import Hashable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Annotated, Any, Literal, Self

import yaml
from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    ValidationError,
    model_validator,
)

from copilot import language
from copilot.evals.matching import normalize
from copilot.questions import Question

OFF_TOPIC = "off_topic"
_SECTION = re.compile(r"(\d{3}) (\S.*)")


class CaseError(Exception):
    """The case file cannot be used; the message names the case and the field."""


@dataclass(frozen=True)
class Target:
    """A section search must find, and a phrase its chunk must hold, if any."""

    directive: str
    section: str
    contains: str | None


def _text(value: Any) -> str:
    """Return ``value``; ``ValueError`` unless it is text with something in it."""
    if not isinstance(value, str):
        raise ValueError(f"{value!r} is not text; put it in quotes")
    if not normalize(value):
        raise ValueError("an entry is empty")
    return value


def _listed(value: Any) -> list[Any]:
    """Return ``value``; ``ValueError`` unless it is a list."""
    # Text would otherwise be read as a list of its letters.
    if not isinstance(value, list):
        raise ValueError("must be a list")
    return value


def _alternatives(value: Any) -> list[Any]:
    """Return an entry's accepted forms: the items of a list, or the one entry."""
    if value == []:
        raise ValueError("a list of alternatives is empty")
    return value if isinstance(value, list) else [value]


def _texts(value: Any) -> tuple[str, ...]:
    """Read a list of texts."""
    return tuple(_text(item) for item in _listed(value))


def _facts(value: Any) -> tuple[tuple[str, ...], ...]:
    """Read a list whose entries are a text or a list of accepted wordings."""
    return tuple(
        tuple(_text(form) for form in _alternatives(entry)) for entry in _listed(value)
    )


def _target(value: Any) -> Target:
    """Read ``"060 3.3.2"`` or ``{section: "060 3.3.2", contains: "..."}``."""
    phrase = None
    if isinstance(value, dict):
        if set(value) != {"section", "contains"}:
            raise ValueError("a section with a phrase takes section and contains")
        phrase, value = _text(value["contains"]), value["section"]
    match = _SECTION.fullmatch(" ".join(_text(value).split()))
    if match is None:
        raise ValueError(f'{value!r} is not a directive and section like "060 3.3.2"')
    return Target(match[1], match[2], phrase)


def _targets(value: Any) -> tuple[tuple[Target, ...], ...]:
    """Read a list whose entries are a section or a list of which one is enough."""
    return tuple(
        tuple(_target(form) for form in _alternatives(entry))
        for entry in _listed(value)
    )


def _english(question: str) -> str:
    """Return ``question``; ``ValueError`` if the app would refuse its language."""
    if language.is_foreign(question):
        raise ValueError("the app would refuse this question as not English")
    return question


_Text = Annotated[str, BeforeValidator(_text)]
_Texts = Annotated[tuple[str, ...], BeforeValidator(_texts)]


class Case(BaseModel):
    """One question with the key to its answer."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    slug: _Text
    level: Literal["curious", "newhire"]
    question: Annotated[Question, AfterValidator(_english)]
    original_question: _Text | None = None
    expected_answer: _Text
    answerable: bool
    missing_source: _Text | None = None
    must_include: Annotated[tuple[tuple[str, ...], ...], BeforeValidator(_facts)] = ()
    must_not_include: _Texts = ()
    expected_sections: Annotated[
        tuple[tuple[Target, ...], ...], BeforeValidator(_targets)
    ] = ()
    tags: _Texts = ()

    @model_validator(mode="after")
    def _fields_agree(self) -> Self:
        """Refuse fields that contradict ``answerable``."""
        if self.answerable and not self.expected_sections:
            raise ValueError("expected_sections: an answerable case needs one")
        if self.answerable and self.missing_source:
            raise ValueError("missing_source: only with answerable: false")
        if self.off_topic and (self.answerable or self.missing_source):
            raise ValueError(
                f"tags: {OFF_TOPIC} needs answerable: false and no missing_source"
            )
        return self

    @property
    def off_topic(self) -> bool:
        """Whether the question is not about the directives' subject."""
        return OFF_TOPIC in self.tags

    @property
    def fingerprint(self) -> str:
        """A hash of all that decides a score; equal means two runs compare."""
        held = {
            name: getattr(self, name)
            for name in type(self).model_fields
            if name not in ("slug", "tags", "original_question")
        }
        # It decides which rate the case counts in, unlike the other tags.
        held["off_topic"] = self.off_topic
        text = json.dumps(held, default=asdict, sort_keys=True)
        return hashlib.sha256(text.encode()).hexdigest()


class _Loader(yaml.SafeLoader):
    """A YAML loader that refuses a key given twice in one mapping."""

    def construct_mapping(self, node: Any, deep: bool = False) -> dict[Hashable, Any]:
        """Build the mapping; by default the first of two values is lost unseen."""
        keys = [self.construct_object(key, deep=True) for key, _ in node.value]
        for key in keys:
            if keys.count(key) > 1:
                raise yaml.constructor.ConstructorError(
                    None, None, f"the key {key!r} is given twice", node.start_mark
                )
        return super().construct_mapping(node, deep)


def load_cases(path: Path) -> tuple[list[Case], str]:
    """Return the cases in ``path`` and the file's SHA-256; raise ``CaseError``."""
    try:
        content = path.read_bytes()
        # A SafeLoader subclass, so it builds plain data only.
        entries = yaml.load(content, Loader=_Loader)
    except (OSError, yaml.YAMLError) as error:
        raise CaseError(f"{path}: {error}") from None
    if not isinstance(entries, list) or not entries:
        raise CaseError(f"{path}: must be a list of cases")
    cases: list[Case] = []
    for position, entry in enumerate(entries, 1):
        if not isinstance(entry, dict):
            raise CaseError(f"case {position}: must be a mapping")
        name = entry.get("slug") or f"case {position}"
        try:
            case = Case.model_validate(entry)
        except ValidationError as error:
            raise CaseError(f"{name}: {_first(error)}") from None
        if any(case.slug == earlier.slug for earlier in cases):
            raise CaseError(f"{name}: slug: given twice")
        cases.append(case)
    return cases, hashlib.sha256(content).hexdigest()


def _first(error: ValidationError) -> str:
    """Describe the first problem as ``field: reason``."""
    problem = error.errors()[0]
    reason = problem["msg"].removeprefix("Value error, ")
    # A check across fields has no location; its message names the field.
    return f"{problem['loc'][0]}: {reason}" if problem["loc"] else reason
