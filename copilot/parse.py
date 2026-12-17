"""Parse an AER directive PDF into its numbered sections."""

import hashlib
import re
from bisect import bisect_right
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from datetime import date, datetime
from itertools import count, dropwhile, groupby, pairwise
from pathlib import Path

from pdfminer.high_level import extract_pages
from pdfminer.layout import (
    LTChar,
    LTContainer,
    LTCurve,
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
# A table's caption is bold, ends this close above the table's first line, and starts
# this close to its left edge, on either side.
CAPTION = re.compile(r"Table ([A-Z]?\d+(?:\.\d+)?)\b")
CAPTION_GAP = 25
CAPTION_SHIFT = 10
# A drawn line is thinner than this, and pieces this close together are one line.
LINE_HEIGHT = 2
# A table's lines share their left and right edge, to this many points. Underlined
# links are drawn lines too, but shorter.
SAME_EDGE = 3
# Footnotes are set this small or smaller, directly under their table.
NOTE_SIZE = 8.5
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
class Table:
    """Where a captioned table's parts are in ``Section.boxes``.

    The caption is ``[start:headings]``, the column headings ``[headings:rows[0]]``
    and the footnotes ``[notes:end]``. Each position in ``rows`` starts a group of
    rows that share a first-column cell.
    """

    number: str
    start: int
    headings: int
    rows: tuple[int, ...]
    notes: int
    end: int


@dataclass(frozen=True)
class Section:
    """A numbered section or appendix, with its text as one string per box.

    ``unread_tables`` pairs the number of each captioned table whose extent is
    unclear with the reason; its text is in ``boxes`` like any other.
    """

    section: str
    heading: str
    boxes: tuple[str, ...]
    tables: tuple[Table, ...] = ()
    unread_tables: tuple[tuple[str, str], ...] = ()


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


@dataclass(frozen=True)
class _Rule:
    """A drawn horizontal line; ``column`` is where its leftmost piece ends."""

    top: float
    x0: float
    x1: float
    column: float

    def matches(self, other: "_Rule") -> bool:
        """Whether both lines could belong to one table."""
        return (
            abs(self.x0 - other.x0) <= SAME_EDGE
            and abs(self.x1 - other.x1) <= SAME_EDGE
        )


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
    cover, lines, rules = _read_lines(path)
    released = re.search(r"Release date:\s*([A-Z][a-z]+ \d{1,2}, \d{4})", cover)
    if not released:
        raise ParseError("no 'Release date: <Month D, YYYY>' on the first page")
    return Directive(
        number=number,
        title=title,
        edition_date=datetime.strptime(released[1], "%B %d, %Y").date(),
        source_url=source_url(number),
        sha256=file_sha256(path),
        sections=_sections(lines, rules, outline, first_page),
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


def _read_lines(path: Path) -> tuple[str, list[_Line], dict[int, list[_Rule]]]:
    """Return the first page's text, and what is between the margins of every page.

    That is the lines of text, and each page's drawn lines from the top.
    """
    cover = ""
    lines = []
    rules = {}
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
        rules[index] = _rules(page)
    return cover, lines, rules


def _curves(item: object) -> Iterator[LTCurve]:
    """Yield every drawn shape in ``item``, however deep in figures."""
    if isinstance(item, LTCurve):
        yield item
    elif isinstance(item, LTContainer):
        for child in item:
            yield from _curves(child)


def _rules(page: LTPage) -> list[_Rule]:
    """Return the page's drawn horizontal lines, from the top."""
    pieces = sorted(
        (page.height - curve.y1, curve.x0, curve.x1)
        for curve in _curves(page)
        if curve.height < LINE_HEIGHT < curve.width
    )
    # A table draws one piece per column.
    rows: list[list[tuple[float, float, float]]] = []
    for piece in pieces:
        if rows and piece[0] - rows[-1][0][0] < LINE_HEIGHT:
            rows[-1].append(piece)
        else:
            rows.append([piece])
    return [
        _Rule(
            top=row[0][0],
            x0=min(x0 for _, x0, _ in row),
            x1=max(x1 for _, _, x1 in row),
            column=min((x0, x1) for _, x0, x1 in row)[1],
        )
        for row in rows
    ]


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


# Bump when a rule changes the text stored: the chunks are then stale.
NORMALIZER_VERSION = 2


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


def _paragraphs(
    segments: Iterable[list[_Line]], edges: dict[int, float]
) -> list[list[_Line]]:
    """Return the lines of each paragraph, cell or heading, in row order.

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
    return paragraphs


def _text(paragraph: list[_Line]) -> str:
    """Return a paragraph's lines as one string."""
    return _join(line.text for line in paragraph)


class _Unread(Exception):
    """A captioned table whose extent is unclear; the message is the reason."""


class _Tables:
    """Finds the tables in a section's paragraphs, from what the pages show."""

    def __init__(
        self, pages: dict[int, list[_Line]], rules: dict[int, list[_Rule]]
    ) -> None:
        self._pages = pages
        self._rules = rules

    def find(
        self, paragraphs: list[list[_Line]]
    ) -> tuple[tuple[Table, ...], tuple[tuple[str, str], ...]]:
        """Return the tables, and the number and reason of each unclear one."""
        tables: list[Table] = []
        unread: list[tuple[str, str]] = []
        for index, paragraph in enumerate(paragraphs):
            if tables and index < tables[-1].end:
                continue
            if not (number := _caption(paragraph[0])):
                continue
            try:
                tables.append(self._read(number, paragraphs, index))
            except _Unread as reason:
                unread.append((number, str(reason)))
        return tuple(tables), tuple(unread)

    def _read(self, number: str, paragraphs: list[list[_Line]], start: int) -> Table:
        """Return the table captioned at ``start``; ``_Unread`` if it is unclear."""
        caption = paragraphs[start][0]
        first = self._first_rule(caption)
        if first is None:
            raise _Unread("no line under its caption")
        page = caption.page
        grids = {page: self._grid(page, first)}
        while not self._next_break(page, grids[page][-1].top, first) and (
            more := self._continued(page + 1, first)
        ):
            page += 1
            grids[page] = more
        under_heads = self._under_headings(caption.page, grids[caption.page])
        last = grids[page][-1].top

        places = [(p[0].page, p[0].top) for p in paragraphs]

        def skip(index: int, page: int, top: float) -> int:
            """Return the first paragraph from ``index`` on that is not above."""
            until = (page, top - SAME_ROW)
            return next(
                i for i in count(index) if i == len(places) or places[i] >= until
            )

        headings = skip(start + 1, caption.page, first.top)
        rows = skip(headings, caption.page, under_heads)
        notes = skip(rows, page, last)
        # Its last line can be one under repeated headings, the rows still to come.
        if last <= self._under_headings(page, grids[page]) or notes == rows:
            raise _Unread("no line closes it")
        body = [line for paragraph in paragraphs[rows:notes] for line in paragraph]
        # All text in the tables is Arial, so this is a paragraph between two tables.
        if any("Times" in line.font for line in body):
            raise _Unread("ordinary text between its lines")
        if notes < len(paragraphs) and _is_row(paragraphs[notes][0], body[-1], first):
            raise _Unread("rows may follow its last line")
        end = notes
        while end < len(paragraphs) and _is_note(paragraphs[end][0], page):
            end += 1
        named = {line.text for p in paragraphs[headings:rows] for line in p}
        return Table(
            number=number,
            start=start,
            headings=headings,
            rows=(rows, *_later_groups(paragraphs, range(rows, notes), named, grids)),
            notes=notes,
            end=end,
        )

    def _first_rule(self, caption: _Line) -> _Rule | None:
        """Return the line drawn right under ``caption``, if there is one."""
        rules = self._rules[caption.page]
        rule = next((rule for rule in rules if rule.top > caption.top), None)
        if rule is None or abs(caption.x0 - rule.x0) > CAPTION_SHIFT:
            return None
        bottom = caption.top
        for line in sorted(self._pages[caption.page], key=lambda line: line.top):
            if (
                "Bold" in line.font
                and bottom < line.top < rule.top
                and line.top - bottom <= TITLE_LEADING
            ):
                bottom = line.top
        return rule if rule.top - bottom <= CAPTION_GAP else None

    def _next_break(self, page: int, below: float, first: _Rule) -> float | None:
        """Return the top of the first caption or heading lower than ``below``.

        No table goes past one. ``first`` is the first line of the table above.
        """
        lines = self._pages.get(page, [])

        def is_caption(line: _Line) -> bool:
            """Whether ``line`` is a caption, even of a table without lines."""
            return (
                _caption(line) is not None
                and (
                    abs(line.x0 - first.x0) <= CAPTION_SHIFT
                    or self._first_rule(line) is not None
                )
                # A bold cell has the rest of its row beside it.
                and all(
                    "Bold" in other.font
                    for other in lines
                    if abs(other.top - line.top) <= SAME_ROW
                )
            )

        return min(
            (
                line.top
                for line in lines
                if line.top > below and (is_caption(line) or _heading(line))
            ),
            default=None,
        )

    def _grid(self, page: int, first: _Rule) -> list[_Rule]:
        """Return the table's lines on ``page``, from ``first`` to the next break."""
        end = self._next_break(page, first.top, first) or float("inf")
        return [
            rule
            for rule in self._rules.get(page, [])
            if first.top <= rule.top < end and rule.matches(first)
        ]

    def _continued(self, page: int, first: _Rule) -> list[_Rule]:
        """Return the table's lines on ``page`` if the page starts with one."""
        rules = self._rules.get(page, [])
        tops = [line.top for line in self._pages.get(page, [])]
        if (
            not rules
            or not rules[0].matches(first)
            or min(tops, default=float("inf")) < rules[0].top - SAME_ROW
        ):
            return []
        return self._grid(page, rules[0])

    def _under_headings(self, page: int, grid: list[_Rule]) -> float:
        """Return the top of the line under the headings, or of the first line.

        Headings are the rows between lines, from the first on, that are all bold.
        """
        under = grid[0].top
        for upper, lower in pairwise(grid):
            between = [
                line
                for line in self._pages.get(page, [])
                if upper.top - SAME_ROW <= line.top < lower.top - SAME_ROW
            ]
            if not all("Bold" in line.font for line in between):
                break
            # Nothing is between the two strokes of a double line.
            under = lower.top if between else under
        return under


def _caption(line: _Line) -> str | None:
    """Return the table's number if ``line`` is set like a caption's first line."""
    match = CAPTION.match(line.text)
    return match[1] if match and "Bold" in line.font else None


def _is_note(line: _Line, page: int) -> bool:
    """Whether ``line`` is set like a footnote under a table ending on ``page``."""
    return line.page == page and "Arial" in line.font and line.size <= NOTE_SIZE


def _is_row(line: _Line, last: _Line, first: _Rule) -> bool:
    """Whether ``line``, found under a table, is set like its ``last`` line.

    ``first`` is the table's first line. Cells are indented from its left edge, and
    captions, footnotes and ordinary text are not.
    """
    return (
        "Arial" in line.font
        and abs(line.size - last.size) < 0.5
        and line.x0 > first.x0 + SAME_EDGE
        and line.page <= last.page + 1
        and not _caption(line)
    )


def _later_groups(
    paragraphs: list[list[_Line]],
    body: range,
    named: set[str],
    grids: dict[int, list[_Rule]],
) -> Iterator[int]:
    """Yield where each group of rows after the first one starts.

    A group starts at a new cell in the first column. ``body`` holds the positions of
    the rows, ``named`` the column headings, and ``grids`` each page's lines.
    """
    column = min(rule.column for grid in grids.values() for rule in grid)
    lines = [(index, line) for index in body for line in paragraphs[index]]
    # Lines drawn in one piece do not show where the first column ends.
    if column > min(rule.x1 for grid in grids.values() for rule in grid) - SAME_EDGE:
        return
    previous: _Line | None = None
    started = body.start
    for index, line in lines:
        repeated = line.page > min(grids) and line.text in named
        if line.x0 >= column - SAME_EDGE or repeated:
            continue
        name, previous = previous, line
        if name is None:
            continue
        moved = line.page != name.page
        if not moved and line.top - name.top <= WRAP_PITCH * line.size:
            continue
        above = max(
            (
                other.top
                for _, other in lines
                if other.page == line.page and other.top < line.top - SAME_ROW
            ),
            default=0.0,
        )
        between = [
            rule.top
            for rule in grids[line.page]
            if (moved or rule.top > name.top) and rule.top < line.top + SAME_ROW
        ]
        # A name set beside the middle of its rows has some of them above it. They
        # cannot be told from the rows of the name before, so the two stay together.
        if above > max(between, default=0.0) and (
            between or line.top - above <= WRAP_PITCH * line.size
        ):
            continue
        if index > started:
            started = index
            yield index


def _sections(
    lines: list[_Line],
    rules: dict[int, list[_Rule]],
    outline: list[str],
    first_page: int,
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
    finder = _Tables(pages, rules)
    sections = []
    for (_, section, _), title, boxes in zip(headings, titles, segments, strict=True):
        paragraphs = _paragraphs(boxes.values(), edges)
        tables, unread = finder.find(paragraphs)
        sections.append(
            Section(section, title, tuple(map(_text, paragraphs)), tables, unread)
        )
    return tuple(sections)
