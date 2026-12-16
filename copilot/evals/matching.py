"""Finds a stated fact in an answer, however its numbers and units are written."""

import re
import unicodedata

# A whole number with its thousands separated: 2,000 or, as the directives write
# it, 2 000. Whole, so that "017,060" stays two directives.
_GROUPED = re.compile(
    "(?<![\\d.,])[1-9]\\d{0,2}(?:[, \u00a0\u202f\u2009]\\d{3})+(?!\\d)"
)
_SEPARATOR = re.compile("[, \u00a0\u202f\u2009]")
# NFKC would glue these to the word before them.
_MARKS = str.maketrans(dict.fromkeys("\u2122\u2120"))
_QUOTES = str.maketrans(
    {
        **dict.fromkeys("‘’‚‛", "'"),
        **dict.fromkeys("“”„‟", '"'),
        "−": "-",
        "­": None,
    }
)
_SPELLINGS = (
    (re.compile(r"(?<=[^\W_])\^(?=-?\d)"), ""),
    (re.compile(r"\bcubic\s+met(?:re|er)s?\b"), "m3"),
    (re.compile(r"\bkilomet(?:re|er)s?\b"), "km"),
    (re.compile(r"(?<=\d)(?:\s*|-)m(?:et(?:re|er)s?)?\b"), " m"),
    (re.compile(r"\bper\s?cent\b"), "%"),
    (re.compile(r"\s+%"), "%"),
    (re.compile(r"(?<=\d)\s*(?=(?:m3|km)\b)"), " "),
)


def normalize(text: str) -> str:
    """Return ``text`` with one spelling for each number, unit, dash and quote."""
    # First: NFKC would turn the separating spaces into plain ones.
    text = _GROUPED.sub(lambda number: _SEPARATOR.sub("", number[0]), text)
    text = text.translate(_MARKS)
    text = unicodedata.normalize("NFKC", text).casefold().translate(_QUOTES)
    text = "".join("-" if unicodedata.category(c) == "Pd" else c for c in text)
    for pattern, spelling in _SPELLINGS:
        text = pattern.sub(spelling, text)
    return " ".join(text.split())


def contains(text: str, entry: str) -> bool:
    """Return whether ``text`` states ``entry`` as a whole word or number.

    "5%" is not in "15%" or "1.5%". An end of ``entry`` that is a symbol may touch
    anything, so "$" is in "$10,000".
    """
    entry = normalize(entry)
    if not entry:
        return False
    before = after = ""
    if entry[0].isalnum():
        before = r"(?<![^\W_])" + (r"(?<!\d[.\u2044])" if entry[0].isdigit() else "")
    elif entry[0] == "-":
        # In "5-20" it is a range, not a minus.
        before = r"(?<![^\W_])"
    if entry[-1].isalnum():
        after = r"(?![^\W_])" + (r"(?!\.\d)" if entry[-1].isdigit() else "")
    return re.search(before + re.escape(entry) + after, normalize(text)) is not None
