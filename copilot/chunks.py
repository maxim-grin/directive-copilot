"""Split parsed directive sections into overlapping text chunks."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import pairwise

from copilot.parse import Section, Table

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
    at most ``MAX_CHARS`` long. Chunks never span two sections. A table is whole in
    one chunk, or if it is too long, each chunk with some of its rows has its caption
    and headings before them. ``tables_left`` names the tables this does not hold for.
    """
    return [
        Chunk(section.section, section.heading, piece)
        for section in sections
        for piece in _slices(*_layout(section))
    ]


def tables_left(sections: Iterable[Section]) -> list[str]:
    """Name each captioned table whose rows can be cut off from it, and why."""
    left = []
    for section in sections:
        reasons = [
            *section.unread_tables,
            *(
                (table.number, "a group of rows is longer than a chunk")
                for table in section.tables
                if not _parts(section.boxes, table)
            ),
        ]
        left += [
            f"table {number} in section {section.section}: {reason}"
            for number, reason in reasons
        ]
    return left


def _layout(section: Section) -> tuple[str, list[tuple[int, int]]]:
    """Return the section's text, and the spans of it that must not be cut.

    A long table's caption and headings are repeated before each of its parts.
    """
    pieces: list[tuple[str, bool]] = []
    done = 0
    for table in section.tables:
        if not (parts := _parts(section.boxes, table)):
            continue
        pieces += [(box, False) for box in section.boxes[done : table.start]]
        done = table.notes
        notes = section.boxes[table.notes : table.end]
        if len(whole := "\n".join([parts[-1], *notes])) <= MAX_CHARS:
            parts[-1], done = whole, table.end
        pieces += [(part, True) for part in parts]
    pieces += [(box, False) for box in section.boxes[done:]]

    spans = []
    position = 0
    for text, solid in pieces:
        if solid:
            spans.append((position, position + len(text)))
        position += len(text) + 1
    return "\n".join(text for text, _ in pieces), spans


def _parts(boxes: Sequence[str], table: Table) -> list[str]:
    """Return the table without its footnotes, in parts that each fit in a chunk.

    Empty if a group of rows is too long to fit with the caption and headings.
    """
    whole = "\n".join(boxes[table.start : table.notes])
    if len(whole) <= MAX_CHARS:
        return [whole]
    top = "\n".join(boxes[table.start : table.rows[0]])
    parts: list[str] = []
    for start, end in pairwise([*table.rows, table.notes]):
        group = "\n".join(boxes[start:end])
        # Room is left for a line that introduces the table, or for the overlap.
        if parts and len(parts[-1]) + 1 + len(group) <= MAX_CHARS - OVERLAP_CHARS:
            parts[-1] += f"\n{group}"
        else:
            parts.append(f"{top}\n{group}")
    return parts if max(map(len, parts)) <= MAX_CHARS else []


def _slices(text: str, solid: Sequence[tuple[int, int]]) -> list[str]:
    """Return the non-empty stripped slices of ``text``, each at most ``MAX_CHARS``.

    None starts or ends inside a ``solid`` span; each is at most ``MAX_CHARS`` long.
    """
    pieces: list[str] = []
    start = 0
    while len(text) - start > MAX_CHARS:
        cut = _cut(text, start)
        # A span that does not fit moves to the next slice, whole.
        cut = next((first - 1 for first, last in solid if first < cut < last), cut)
        pieces.append(text[start:cut])
        start = _next_start(text, cut)
        # Nothing up to the end of a span is repeated.
        start = max([start, *(last + 1 for _, last in solid if last <= cut)])
        for first, last in solid:
            if first == cut + 1 and last - start > MAX_CHARS:
                start = first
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
    for index in range(max(cut - OVERLAP_CHARS - 1, 0), cut - 1):
        if text[index] in " \n":
            return index + 1
    return max(cut - OVERLAP_CHARS, 0)
