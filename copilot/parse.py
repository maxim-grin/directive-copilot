"""Parse an AER directive PDF into its numbered sections."""

import hashlib
import re
from bisect import bisect_right
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from itertools import groupby
from pathlib import Path

from pdfminer.high_level import extract_pages
from pdfminer.layout import LTChar, LTTextContainer, LTTextLine
from pdfminer.pdfdocument import PDFDocument, PDFNoOutlines
from pdfminer.pdfpage import PDFPage
from pdfminer.pdfparser import PDFParser
from pdfminer.pdftypes import resolve1, str_value
from pdfminer.psparser import PSLiteral, literal_name
from pdfminer.utils import decode_text

SOURCE_URL = "https://static.aer.ca/prd/documents/directives/Directive{}.pdf"
# Running heads and footers sit this close to the page's edge.
MARGIN = 50
# How far apart the tops of two lines on the same visual row can be.
SAME_ROW = 3
# How far below the line before it a wrapped heading title continues.
TITLE_LEADING = 15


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
        source_url=SOURCE_URL.format(number),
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
                lines.append(
                    _Line(
                        page=index,
                        box=number,
                        top=top,
                        x0=first.x0,
                        font=first.fontname,
                        size=first.size,
                        text=_mark_powers(line, chars),
                    )
                )
    return cover, lines


def _mark_powers(line: LTTextLine, chars: list[LTChar]) -> str:
    """Return the line's text with ``^`` before each raised number."""
    # Without the mark, "10³ m³" reaches the model as "103 m3".
    body = Counter(round(c.size, 1) for c in chars).most_common(1)[0][0]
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


def _join(lines: Iterable[str]) -> str:
    """Join wrapped lines with a space, or none after a trailing hyphen."""
    text = ""
    for line in lines:
        words = " ".join(line.split())
        gap = "" if not text or text.endswith("-") else " "
        text = f"{text}{gap}{words}" if words else text
    return text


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


def _texts(segments: Iterable[list[_Line]]) -> tuple[str, ...]:
    """Return one string per box, its lines and the boxes both in row order."""
    # A box can hold two table columns, and the library's order swapped their
    # values; each line goes through the row ordering as a box of its own.
    ordered = [
        [line for [line] in _in_rows([line] for line in segment)]
        for segment in segments
    ]
    return tuple(_join(line.text for line in segment) for segment in _in_rows(ordered))


def _sections(
    lines: list[_Line], outline: list[str], first_page: int
) -> tuple[Section, ...]:
    """Group ``lines`` under their headings; raise if the outline disagrees."""
    pages = {
        page: list(found) for page, found in groupby(lines, lambda line: line.page)
    }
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
        Section(section, title, _texts(found.values()))
        for (_, section, _), title, found in zip(
            headings, titles, segments, strict=True
        )
    )
