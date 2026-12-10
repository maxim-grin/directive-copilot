"""Parse an AER directive PDF into its numbered sections."""

import hashlib
import re
from bisect import bisect_right
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from datetime import date, datetime
from itertools import dropwhile, groupby
from pathlib import Path

from pdfminer.high_level import extract_pages
from pdfminer.layout import (
    LTChar,
    LTContainer,
    LTImage,
    LTPage,
    LTTextContainer,
    LTTextLine,
)
from pdfminer.pdfdocument import PDFDocument, PDFNoOutlines
from pdfminer.pdfpage import PDFPage
from pdfminer.pdfparser import PDFParser
from pdfminer.pdftypes import resolve1, str_value, stream_value
from pdfminer.psparser import PSLiteral, literal_name
from pdfminer.utils import decode_text

SOURCE_URL = "https://static.aer.ca/prd/documents/directives/Directive{}.pdf"


def source_url(directive: str) -> str:
    """Return the AER PDF link; ``ValueError`` unless alphanumeric."""
    if not re.fullmatch(r"[0-9A-Za-z]+", directive):
        raise ValueError(f"not a directive number: {directive!r}")
    return SOURCE_URL.format(directive)


# Running heads and footers sit this close to the page's edge.
MARGIN = 50
# How far apart the tops of two lines on the same visual row can be.
SAME_ROW = 3
# How far below the line before it a wrapped heading title continues.
TITLE_LEADING = 15
# Directive 017 draws many list numbers as images, about 10.6 pt high, 8 to 14 pt
# wide and at most 9 pt before their item's text.
NUMBER_WIDTHS = (6.0, 16.0)
NUMBER_HEIGHTS = (9.5, 12.0)
NUMBER_GAP = 20
# Body lines are 11 pt on a 17 pt pitch and paragraphs 24 pt or more apart.
WRAP_PITCH = 1.7
# A list item's wrapped lines start this far right of its marker, at most.
HANGING_INDENT = 40
LIST_MARKER = re.compile(r"(?:\d{1,2}\)|[a-z]\)|[ivxl]+\)|[-•])(?:\s|$)")
# SHA-256 of the pixels each number shows (the soft mask, if the image has one:
# the image itself is a flat colour), read off the rendered bitmaps.
LIST_NUMBERS = {
    "c3364a97aa7c10b6bf694f881be95aded439c19bb9a82a6ae8b15af92ade5f15": "1)",
    "dcafd9eaeb51e27d662d1809f860b3684e55dac6486fb1bfb9b4d7bef4eab993": "2)",
    "4931a78b83e1573e71387712cf33502bf547b11f5bf1c9988bafa1d1ba4b759d": "2)",
    "46fadbb61acbe5be043bfcef31b2338ac62d55ad8aab8d0696ce2e6434486f4f": "2)",
    "ccc84076b508fefd2add07aaf93b715169901ad155eae06be77244263fedf210": "3)",
    "379d2e5f1ef424cf557dd4278bc655ee8751333f33faeae5e7983b12e504d4f8": "3)",
    "7f853ff0a0bbc0f98c5867058ea25782efc163479bd34103c422fb81391ca024": "3)",
    "7eca0d39af2e57b17aea9c479a1c46bbe5a285985071502ac62b84429320262d": "4)",
    "6b60b15d0dd4f7f62c0b7db2ae60b36385e096597f40c0ad7fd42248d9359149": "5)",
    "b2b671e3248600f9ed362395517ca86d3891fec5ed155922bebbfab12a0d71a9": "5)",
    "638ed1b7d0b613c852369094bdea82ba9340cf09194909faf61911e74936ddfc": "6)",
    "0d0cefb0ebfe10f6184895ceca9879ee251d0a9520e727f2438c82a6891a8f0a": "7)",
    "6b729274c4952858b30d9f1835e901cc402c47fa786a2079f2292c1370360d8f": "8)",
    "633252623ddfd9a31ef5dab28da832ee5aa4560f3e3a0477d1141cd75b212108": "8)",
    "485a6c27965a95f3d58bb30ad73345ff1dd1fa4ab2e544ce322d34ae5d3ad738": "9)",
    "3defcb359d7c67fb3d78ae6a4dc43adb16d836db1959794bc24cea342c3909e2": "9)",
    "14c8167e9fc16a2998a31ebd0cd8ef1a5eefcfc5f909342eaa5ed98dd5c734f0": "10)",
    "8499579f61adf97d426f9b53a03f54057b35625ff86db1dab4f0469a80e1ce4b": "11)",
    "05f92ea26405fc4006215045f4edfe85860f7f36ebade23ce3f66da0a4d1fc3b": "11)",
    "5f0daf37757bf6dca9c1a89c4d706e1c8a7d209e1994a6f18c4b034ea4ba69ea": "12)",
}


class ParseError(Exception):
    """A PDF that can't be read as a directive; the message starts with its name."""


@dataclass(frozen=True)
class Section:
    """A numbered section or appendix, with its text as one string per box."""

    section: str
    heading: str
    boxes: tuple[str, ...]


@dataclass(frozen=True)
class Directive:
    """One edition of a directive; ``sections`` are every heading, in page order."""

    number: str
    title: str
    edition_date: date
    source_url: str
    sha256: str
    sections: tuple[Section, ...]


@dataclass(frozen=True)
class _Line:
    """A line of text; ``top`` is measured down from the page's top edge."""

    page: int
    box: int
    top: float
    x0: float
    x1: float
    lead: float  # width of the first word
    font: str
    size: float
    text: str


def file_sha256(path: Path) -> str:
    """Return the file's SHA-256 as hex; raise ``OSError`` if it can't be read."""
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def parse_pdf(path: Path) -> Directive:
    """Read a directive's sections from section 1 on; raise ``ParseError``."""
    try:
        return _parse(path)
    except Exception as exc:
        # pdfminer raises many unrelated types on a damaged file.
        reason = exc if isinstance(exc, ParseError) else repr(exc)
        raise ParseError(f"{path.name}: {reason}") from exc


def _parse(path: Path) -> Directive:
    """Do the work of ``parse_pdf``; errors don't name the file yet."""
    number, title, outline, first_page = _document_info(path)
    cover, lines = _read_lines(path)
    released = re.search(r"Release date:\s*([A-Z][a-z]+ \d{1,2}, \d{4})", cover)
    if not released:
        raise ParseError("no 'Release date: <Month D, YYYY>' on the first page")
    return Directive(
        number=number,
        title=title,
        edition_date=datetime.strptime(released[1], "%B %d, %Y").date(),
        source_url=source_url(number),
        sha256=file_sha256(path),
        sections=_sections(lines, outline, first_page),
    )


def _document_info(path: Path) -> tuple[str, str, list[str], int]:
    """Return number, title, outline titles and the 0-based page of section 1."""
    with path.open("rb") as file:
        document = PDFDocument(PDFParser(file))
        raw = decode_text(str_value(document.info[0]["Title"]))
        named = re.match(r"Directive (\d{3}): (.*)", raw.strip())
        if not named:
            raise ParseError(f"title {raw!r} is not 'Directive NNN: ...'")
        try:
            entries = list(document.get_outlines())
        except PDFNoOutlines:
            raise ParseError("no outline") from None
        pages = {
            page.pageid: index
            for index, page in enumerate(PDFPage.create_pages(document))
        }
        for _, entry, dest, action, _ in entries:
            if not re.match(r"1\s", entry.strip()):
                continue
            target = resolve1(dest if dest is not None else resolve1(action)["D"])
            if isinstance(target, PSLiteral):
                target = literal_name(target)
            if isinstance(target, str | bytes):
                target = resolve1(document.get_dest(target))
            if isinstance(target, dict):
                target = resolve1(target["D"])
            titles = [item[1].strip() for item in entries]
            return named[1], named[2], titles, pages[target[0].objid]
    raise ParseError("no outline entry for section 1")


def _read_lines(path: Path) -> tuple[str, list[_Line]]:
    """Return the first page's text and every page's lines between the margins."""
    cover = ""
    lines = []
    for index, page in enumerate(extract_pages(path)):
        boxes = (item for item in page if isinstance(item, LTTextContainer))
        found: list[_Line] = []
        for number, box in enumerate(boxes):
            if index == 0:
                cover += box.get_text()
            for line in box:
                if not isinstance(line, LTTextLine):
                    continue
                top = page.height - line.y1
                if top < MARGIN or page.height - line.y0 > page.height - MARGIN:
                    continue
                chars = [
                    c for c in line if isinstance(c, LTChar) and c.get_text().strip()
                ]
                if not chars:
                    continue
                first = chars[0]
                found.append(
                    _Line(
                        page=index,
                        box=number,
                        top=top,
                        x0=first.x0,
                        x1=max(c.x1 for c in chars),
                        lead=_first_word_end(line, first) - first.x0,
                        font=first.fontname,
                        # Not the first glyph's: bullets are set smaller.
                        size=_body_size(chars),
                        text=_mark_powers(line, chars),
                    )
                )
        _add_list_numbers(page, index + 1, found)
        lines += found
    return cover, lines


def _first_word_end(line: LTTextLine, first: LTChar) -> float:
    """Return the right edge of the word that ``first`` starts."""
    end = first.x1
    for item in dropwhile(lambda c: c is not first, line):
        if not item.get_text().strip():
            break
        if isinstance(item, LTChar):
            end = item.x1
    return end


def _images(item: object) -> Iterator[LTImage]:
    """Yield every image in ``item``, however deep in figures."""
    if isinstance(item, LTImage):
        yield item
    elif isinstance(item, LTContainer):
        for child in item:
            yield from _images(child)


def _add_list_numbers(page: LTPage, number: int, lines: list[_Line]) -> None:
    """Write each list number drawn as an image before the text of its item's line.

    Changes ``lines``, those of page ``number``. Raises ``ParseError`` for a known
    number with no line beside it, and for an unknown image that has a number's
    size and a line beside it. Other images are ignored.
    """
    for image in _images(page):
        if not (
            NUMBER_WIDTHS[0] <= image.width <= NUMBER_WIDTHS[1]
            and NUMBER_HEIGHTS[0] <= image.height <= NUMBER_HEIGHTS[1]
        ):
            continue
        top = page.height - image.y1
        beside = [
            (line.x0 - image.x1, index)
            for index, line in enumerate(lines)
            if abs(line.top - top) <= SAME_ROW and 0 < line.x0 - image.x1 <= NUMBER_GAP
        ]
        mask = image.stream.get("SMask")
        pixels = (stream_value(mask) if mask else image.stream).get_data()
        digest = hashlib.sha256(pixels).hexdigest()
        label = LIST_NUMBERS.get(digest)
        if beside and label:
            index = min(beside)[1]
            lines[index] = replace(lines[index], text=f"{label} {lines[index].text}")
        # Ignoring either would drop a number the text may refer to.
        elif beside:
            raise ParseError(f"page {number}: unknown list-number image {digest}")
        elif label:
            raise ParseError(
                f"page {number}: list number {label} has no line beside it"
            )


def _body_size(chars: list[LTChar]) -> float:
    """Return the most common size of ``chars``, to a tenth of a point."""
    return Counter(round(c.size, 1) for c in chars).most_common(1)[0][0]


def _mark_powers(line: LTTextLine, chars: list[LTChar]) -> str:
    """Return the line's text with ``^`` before each raised number."""
    # Without the mark, "10³ m³" reaches the model as "103 m3".
    body = _body_size(chars)
    base = min(c.y0 for c in chars if round(c.size, 1) == body)
    text = ""
    for raised, run in groupby(
        line,
        lambda c: isinstance(c, LTChar) and c.size < 0.8 * body and c.y0 > base + 1.5,
    ):
        part = "".join(c.get_text() for c in run)
        # Digits, decimals such as exponents, and lists of footnote marks.
        if raised and re.fullmatch(r"[-−]?\d+(?:[.,] ?\d+)*,?", part.strip()):
            part = part.replace(part.strip(), f"^{part.strip()}")
        text += part
    return text.strip()


def _numbered(text: str) -> tuple[str, str] | None:
    """Split ``text`` into section id and the rest, or ``None`` if unnumbered."""
    if match := re.match(r"(\d+(?:\.\d+)*)(?:\s|$)", text):
        return match[1], text[match.end() :]
    if match := re.match(r"Appendix\s+(\d+)\b", text):
        return f"Appendix {match[1]}", text[match.end() :]
    return None


def _heading(line: _Line) -> tuple[str, str] | None:
    """Return section id and rest of line if ``line`` starts a heading."""
    found = _numbered(line.text)
    if not found or "Arial" not in line.font:
        return None
    if found[0].startswith("Appendix"):
        return found if line.size >= 10.9 else None
    return found if line.size >= 9.9 and line.x0 <= 105 else None


def _title_lines(heading: _Line, page: list[_Line]) -> list[_Line]:
    """Return the lines that carry the rest of ``heading``'s title."""
    others = [line for line in page if line != heading and _heading(line)]
    candidates = sorted(
        (
            line
            for line in page
            if line != heading
            and "Arial" in line.font
            # Some titles are set smaller than the number beside them, which
            # left their headings empty; only wrapped lines must match in size.
            and (
                abs(line.top - heading.top) <= SAME_ROW
                or abs(line.size - heading.size) <= 0.5
            )
            and line.top >= heading.top - SAME_ROW
        ),
        key=lambda line: (line.top > heading.top + SAME_ROW, line.top, line.x0),
    )
    title: list[_Line] = []
    previous = heading.top
    for line in candidates:
        same_row = abs(line.top - heading.top) <= SAME_ROW
        if not same_row and (
            line.top - previous > TITLE_LEADING
            # The next heading's row ends this title, number and words alike.
            or any(abs(line.top - other.top) <= SAME_ROW for other in others)
        ):
            break
        if line not in others:
            title.append(line)
            previous = max(previous, line.top)
    return title


# Bump when a rule changes the text produced: stored chunks are then stale.
NORMALIZER_VERSION = 1


def normalize(text: str) -> str:
    """Return ``text`` as one line, reading each newline as a line wrap.

    Runs of whitespace become one space. A line ending in a hyphen attached to a
    word joins the next with no space, keeping the hyphen.
    """
    joined = ""
    for line in text.split("\n"):
        words = " ".join(line.split())
        hyphenated = joined.endswith("-") and joined[-2:-1] not in ("", " ")
        gap = "" if not joined or hyphenated else " "
        joined = f"{joined}{gap}{words}" if words else joined
    return joined


def _join(lines: Iterable[str]) -> str:
    """Join wrapped lines into one normalized string."""
    return normalize("\n".join(lines))


def _wraps(previous: _Line, line: _Line, edge: float) -> bool:
    """Whether ``line`` continues ``previous``'s paragraph.

    ``edge`` is the rightmost ``x1`` on the page. The text is ragged-right, so a
    wrap is a first word that did not fit, not a line that reaches the edge.
    Fonts are not compared: a sentence can wrap from roman into italics.
    """
    indent = line.x0 - previous.x0
    hanging = LIST_MARKER.match(previous.text) and 0 < indent <= HANGING_INDENT
    return (
        line.page == previous.page
        and SAME_ROW < line.top - previous.top <= WRAP_PITCH * previous.size
        and abs(line.size - previous.size) <= 0.5
        and not LIST_MARKER.match(line.text)
        and (abs(indent) <= 2 or bool(hanging))
        # A space is about a quarter of the font size.
        and previous.x1 + 0.25 * previous.size + line.lead > edge
    )


def _position(segment: list[_Line]) -> tuple[int, float, float, str]:
    """Return a box's page, top and left edge, then its text to settle ties."""
    return (
        segment[0].page,
        min(line.top for line in segment),
        min(line.x0 for line in segment),
        " ".join(line.text for line in segment),
    )


def _in_rows(segments: Iterable[list[_Line]]) -> list[list[_Line]]:
    """Order boxes by page, row and left edge, whatever order they arrive in."""
    # The library's own order reads down table columns, splitting each row, and
    # changes from run to run on equal distances.
    page, top = 0, -1.0
    placed = []
    for segment in sorted(segments, key=_position):
        here, start, left, _ = _position(segment)
        # Cells of one row start slightly apart, so rounding their tops splits it.
        if here != page or start - top > SAME_ROW:
            page, top = here, start
        placed.append(((page, top, left), segment))
    return [segment for _, segment in sorted(placed, key=lambda item: item[0])]


def _texts(segments: Iterable[list[_Line]], edges: dict[int, float]) -> tuple[str, ...]:
    """Return one string per paragraph, cell or heading, in row order.

    Boxes and the lines in each are ordered by row; ``edges`` holds each page's
    rightmost ``x1``.
    """
    # A box can hold two table columns, and the library's order swapped their
    # values; each line goes through the row ordering as a box of its own.
    ordered = [
        [line for [line] in _in_rows([line] for line in segment)]
        for segment in segments
    ]
    paragraphs: list[list[_Line]] = []
    # The library gives each wrapped line a box of its own.
    for segment in _in_rows(ordered):
        last = paragraphs[-1][-1] if paragraphs else None
        if last and _wraps(last, segment[0], edges[last.page]):
            paragraphs[-1] += segment
        else:
            paragraphs.append(list(segment))
    return tuple(_join(line.text for line in found) for found in paragraphs)


def _sections(
    lines: list[_Line], outline: list[str], first_page: int
) -> tuple[Section, ...]:
    """Group ``lines`` under their headings; raise if the outline disagrees."""
    pages = {
        page: list(found) for page, found in groupby(lines, lambda line: line.page)
    }
    edges = {page: max(line.x1 for line in found) for page, found in pages.items()}
    headings = sorted(
        ((line, found[0], found[1]) for line in lines if (found := _heading(line))),
        key=lambda item: (item[0].page, item[0].top),
    )
    # Cover and contents repeat the numbers, so nothing before section 1 counts.
    start = next(
        (
            index
            for index, (line, section, _) in enumerate(headings)
            if section == "1" and line.page >= first_page
        ),
        None,
    )
    if start is None:
        raise ParseError("no heading for section 1")
    headings = headings[start:]

    counts = Counter(section for _, section, _ in headings)
    if repeated := [section for section, count in counts.items() if count > 1]:
        raise ParseError(f"repeated section numbers: {', '.join(repeated)}")
    # A heading the rules miss would silently file its text under the one above.
    if missing := [
        entry
        for entry in outline
        if (found := _numbered(entry)) and found[0] not in counts
    ]:
        raise ParseError(f"outline entries without a heading: {'; '.join(missing)}")

    titles = []
    used = set()
    for line, _, rest in headings:
        wrapped = _title_lines(line, pages[line.page])
        titles.append(_join([rest, *(part.text for part in wrapped)]))
        used.update([line, *wrapped])

    # By position, because the library can emit text above a heading after it.
    keys = [(line.page, line.top) for line, _, _ in headings]
    segments: list[dict[tuple[int, int], list[_Line]]] = [{} for _ in headings]
    for line in lines:
        index = bisect_right(keys, (line.page, line.top + SAME_ROW)) - 1
        if index >= 0 and line not in used:
            segments[index].setdefault((line.page, line.box), []).append(line)
    return tuple(
        Section(section, title, _texts(found.values(), edges))
        for (_, section, _), title, found in zip(
            headings, titles, segments, strict=True
        )
    )
