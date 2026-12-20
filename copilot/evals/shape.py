"""Read an answer's shape: a short first paragraph, then the details.

Kept apart from ``scoring.py`` and ``matching.py``: those are hashed into a saved
run's ``marking_sha256``, and changing them makes every comparison warn.
"""

import re

MAX_SHORT_WORDS = 40
# What a neighbour has no use for in the short answer. A plural counts ("licensees").
_JARGON = {
    "10³ m³": re.compile(r"(?<![\d.^])10(?:\^?3|³)\s*m(?:\^?3|³)"),
    "aaaqo": re.compile(r"\baaaqos?\b", re.IGNORECASE),
    "lahee": re.compile(r"\blahee\b", re.IGNORECASE),
    "licensee": re.compile(r"\blicensees?\b", re.IGNORECASE),
    "mol/kmol": re.compile(r"\bmol/kmol\b", re.IGNORECASE),
}
JARGON = tuple(_JARGON)
_BLANK_LINE = re.compile(r"\r?\n[ \t]*\r?\n")


def first_paragraph(answer: str) -> tuple[str, bool]:
    """Return the first paragraph, and whether more follows a blank line."""
    head, *rest = _BLANK_LINE.split(answer.strip(), maxsplit=1)
    return head, bool(rest)


def short_words(answer: str) -> int:
    """Return the number of words in the first paragraph."""
    return len(first_paragraph(answer)[0].split())


def jargon_in(answer: str) -> list[str]:
    """Return the jargon terms in the first paragraph, sorted, in lower case."""
    head = first_paragraph(answer)[0]
    return sorted(term for term, pattern in _JARGON.items() if pattern.search(head))
