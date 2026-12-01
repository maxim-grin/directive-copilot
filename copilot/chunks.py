"""Split parsed directive sections into overlapping text chunks."""

from collections.abc import Iterable
from dataclasses import dataclass

from copilot.parse import Section

MAX_CHARS = 3200
OVERLAP_CHARS = 400


@dataclass(frozen=True)
class Chunk:
    """A slice of one section's text, with the section's number and heading."""

    section: str
    heading: str
    text: str


def chunk_sections(sections: Iterable[Section]) -> list[Chunk]:
    """Return the chunks of each section in order; a section without text yields none.

    Every chunk is a stripped slice of its own section's boxes joined by newlines,
    at most ``MAX_CHARS`` long. Chunks never span two sections.
    """
    chunks: list[Chunk] = []
    for section in sections:
        whole = "\n".join(section.boxes)
        chunks.extend(
            Chunk(section.section, section.heading, piece) for piece in _slices(whole)
        )
    return chunks


def _slices(text: str) -> list[str]:
    """Return the non-empty stripped slices of ``text``, each at most ``MAX_CHARS``."""
    pieces: list[str] = []
    start = 0
    while len(text) - start > MAX_CHARS:
        cut = _cut(text, start)
        pieces.append(text[start:cut])
        start = _next_start(text, cut)
    pieces.append(text[start:])
    stripped = (piece.strip() for piece in pieces)
    return [piece for piece in stripped if piece]


def _cut(text: str, start: int) -> int:
    """Return where the slice starting at ``start`` ends.

    The cut is searched only in (start + OVERLAP_CHARS, start + MAX_CHARS]. A cut
    at or before start + OVERLAP_CHARS would leave the next start behind this one,
    and the split would never finish.
    """
    low = start + OVERLAP_CHARS + 1
    high = start + MAX_CHARS + 1
    newline = text.rfind("\n", low, high)
    if newline != -1:
        return newline
    # Cut after the period so the slice ends in a sentence.
    sentence = text.rfind(". ", low - 1, high)
    if sentence != -1:
        return sentence + 1
    space = text.rfind(" ", low, high)
    if space != -1:
        return space
    return start + MAX_CHARS


def _next_start(text: str, cut: int) -> int:
    """Return where the slice after one ending at ``cut`` starts.

    It is the first position p with cut - OVERLAP_CHARS <= p < cut that follows a
    space or newline, so the overlap is 1 to OVERLAP_CHARS and no word is split.
    """
    for index in range(cut - OVERLAP_CHARS - 1, cut - 1):
        if text[index] in " \n":
            return index + 1
    return cut - OVERLAP_CHARS
