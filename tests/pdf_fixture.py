"""Small generated PDFs, so the parser's rules are testable one at a time."""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Text:
    """One run of text; ``y`` is the baseline, measured from the page's top."""

    x: float
    y: float
    text: str
    font: str = "Times"
    size: float = 11


@dataclass(frozen=True)
class Image:
    """A grey one-pixel-per-byte bitmap; ``y`` is its top, from the page's top."""

    x: float
    y: float
    pixels: bytes
    width: float = 9
    height: float = 10.56


@dataclass(frozen=True)
class Rule:
    """A drawn horizontal line, half a point thick; ``y`` is from the page's top."""

    x0: float
    x1: float
    y: float


def write_pdf(
    path: Path,
    pages: Sequence[Sequence[Text | Image | Rule]],
    title: str,
    outline: list[tuple[str, int]],
) -> Path:
    """Write ``pages`` to ``path``; ``outline`` pairs a title with a 0-based page."""
    fonts = {
        "Times": "TimesNewRomanPSMT",
        "Arial": "ArialMT",
        "Arial-Bold": "Arial-BoldMT",
    }
    objects: list[bytes] = []

    def add(body: str | bytes) -> int:
        objects.append(body.encode("latin-1") if isinstance(body, str) else body)
        return len(objects)

    def literal(value: str) -> str:
        for old, new in (("\\", "\\\\"), ("(", "\\("), (")", "\\)")):
            value = value.replace(old, new)
        return f"({value})"

    catalog, tree, info, root = add(""), add(""), add(""), add("")
    # Equal widths for every glyph: the parser reads positions, not typography.
    widths = " ".join(["500"] * 224)
    resources = {}
    for key, base in fonts.items():
        descriptor = add(
            f"<< /Type /FontDescriptor /FontName /{base} /Flags 32 "
            "/FontBBox [0 -200 1000 900] /ItalicAngle 0 /Ascent 900 /Descent -200 "
            "/CapHeight 700 /StemV 80 >>"
        )
        resources[key] = add(
            f"<< /Type /Font /Subtype /TrueType /BaseFont /{base} /FirstChar 32 "
            f"/LastChar 255 /Widths [{widths}] /Encoding /WinAnsiEncoding "
            f"/FontDescriptor {descriptor} 0 R >>"
        )
    font_refs = " ".join(f"/{key} {ref} 0 R" for key, ref in resources.items())
    page_refs = []
    for shown in pages:
        drawn: list[str] = []
        images: list[str] = []
        for r in shown:
            if isinstance(r, Text):
                drawn.append(
                    f"BT /{r.font} {r.size} Tf 1 0 0 1 {r.x} {792 - r.y} Tm "
                    f"{literal(r.text)} Tj ET\n"
                )
                continue
            if isinstance(r, Rule):
                drawn.append(f"{r.x0} {792 - r.y - 0.5} {r.x1 - r.x0} 0.5 re f\n")
                continue
            ref = add(
                b"<< /Type /XObject /Subtype /Image /Width %d /Height 1 "
                b"/ColorSpace /DeviceGray /BitsPerComponent 8 /Length %d >>\n"
                b"stream\n%s\nendstream" % (len(r.pixels), len(r.pixels), r.pixels)
            )
            name = f"Im{len(images)}"
            images.append(f"/{name} {ref} 0 R")
            drawn.append(
                f"q {r.width} 0 0 {r.height} {r.x} {792 - r.y - r.height} cm "
                f"/{name} Do Q\n"
            )
        stream = "".join(drawn).encode("cp1252")
        content = add(
            b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream)
        )
        page_refs.append(
            add(
                f"<< /Type /Page /Parent {tree} 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << {font_refs} >> "
                f"/XObject << {' '.join(images)} >> >> /Contents {content} 0 R >>"
            )
        )
    items = [add("") for _ in outline]
    for index, (heading, page) in enumerate(outline):
        links = f"/Parent {root} 0 R"
        if index:
            links += f" /Prev {items[index - 1]} 0 R"
        if index + 1 < len(items):
            links += f" /Next {items[index + 1]} 0 R"
        objects[items[index] - 1] = (
            f"<< /Title {literal(heading)} {links} "
            f"/Dest [{page_refs[page]} 0 R /Fit] >>"
        ).encode("cp1252")
    outlines = f" /Outlines {root} 0 R" if items else ""
    objects[catalog - 1] = f"<< /Type /Catalog /Pages {tree} 0 R{outlines} >>".encode()
    kids = " ".join(f"{ref} 0 R" for ref in page_refs)
    objects[tree - 1] = (
        f"<< /Type /Pages /Kids [{kids}] /Count {len(page_refs)} >>".encode()
    )
    objects[info - 1] = f"<< /Title {literal(title)} >>".encode("cp1252")
    if items:
        objects[root - 1] = (
            f"<< /Type /Outlines /First {items[0]} 0 R /Last {items[-1]} 0 R "
            f"/Count {len(items)} >>"
        ).encode()
    else:
        objects[root - 1] = b"<< >>"

    out = bytearray(b"%PDF-1.7\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\n" % (
        len(objects) + 1,
        catalog,
        info,
    )
    out += b"startxref\n%d\n%%%%EOF\n" % xref
    path.write_bytes(bytes(out))
    return path


DEFAULT_SECTIONS = (
    ("1", "Introduction", "Flare stacks must meet noise limits."),
    ("1.1", "Weigh scales", "Trucks are weighed empty and full."),
)


def directive_pdf(
    path: Path,
    number: str = "099",
    released: str = "May 4, 2030",
    sections: Sequence[tuple[str, str, str]] = DEFAULT_SECTIONS,
) -> Path:
    """Write a cover and one page of ``(number, title, body)`` sections."""
    page = []
    for index, (section, heading, body) in enumerate(sections):
        y = 100 + 60 * index
        page += [
            Text(99, y, section, "Arial"),
            Text(135, y, heading, "Arial"),
            Text(99, y + 20, body),
        ]
    cover = [Text(72, 100, f"Release date: {released}")]
    return write_pdf(
        path,
        [cover, page],
        f"Directive {number}: Test Directive",
        [("1 Introduction", 1)],
    )
