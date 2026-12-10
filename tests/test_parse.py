"""Parsing directive PDFs into sections."""

import re
from collections.abc import Iterator, Sequence
from datetime import date
from hashlib import sha256
from pathlib import Path

import pytest
from pdf_fixture import Image, Text, directive_pdf, write_pdf
from pdfminer.high_level import extract_pages
from pdfminer.layout import LTContainer, LTImage

from copilot.chunks import chunk_sections
from copilot.grading import citation_is_valid
from copilot.graph import Citation
from copilot.parse import (
    LIST_NUMBERS,
    Directive,
    ParseError,
    Section,
    _in_rows,
    _Line,
    normalize,
    parse_pdf,
)
from copilot.search import Passage

RAW = Path(__file__).parent.parent / "data" / "raw"
COVER = [Text(72, 100, "Release date: May 4, 2030")]
OUTLINE = [("1 Introduction", 1)]


def heading(number: str, title: str, y: float) -> list[Text]:
    return [Text(99, y, number, "Arial"), Text(135, y, title, "Arial")]


INTRO = heading("1", "Introduction", 100)


def build(
    tmp_path: Path,
    *pages: Sequence[Text | Image],
    outline: list[tuple[str, int]] = OUTLINE,
    cover: list[Text] = COVER,
) -> Path:
    return write_pdf(
        tmp_path / "test.pdf",
        [cover, *pages],
        "Directive 099: Test Directive",
        outline,
    )


def boxes(directive: Directive) -> dict[str, tuple[str, ...]]:
    return {s.section: s.boxes for s in directive.sections}


def test_headings_split_text_into_sections(tmp_path: Path) -> None:
    page = [
        Text(99, 30, "Running head"),
        *INTRO,
        Text(99, 130, "Intro body."),
        *heading("1.1", "Purpose of", 160),
        Text(135, 173, "This Test", "Arial"),
        Text(99, 193, "Purpose body."),
        Text(99, 770, "Footer"),
    ]
    sections = parse_pdf(build(tmp_path, page)).sections
    assert [(s.section, s.heading, s.boxes) for s in sections] == [
        ("1", "Introduction", ("Intro body.",)),
        ("1.1", "Purpose of This Test", ("Purpose body.",)),
    ]


def test_a_title_stops_at_the_next_headings_row(tmp_path: Path) -> None:
    page = [
        *INTRO,
        *heading("1.1", "Purpose", 160),
        Text(99, 174, "1.2", "Arial"),
        Text(135, 173.5, "Scope", "Arial"),
    ]
    sections = parse_pdf(build(tmp_path, page)).sections
    assert [s.heading for s in sections] == ["Introduction", "Purpose", "Scope"]


def test_a_title_beside_the_number_may_be_set_smaller(tmp_path: Path) -> None:
    page = [
        *INTRO,
        Text(99, 160, "1.1", "Arial"),
        Text(135, 160.5, "Record Keeping", "Arial", size=9.96),
        Text(135, 173, "A Smaller Caption", "Arial", size=9.96),
        Text(300, 160, "Body beside."),
    ]
    section = parse_pdf(build(tmp_path, page)).sections[-1]
    assert section.heading == "Record Keeping"
    assert section.boxes == ("Body beside.", "A Smaller Caption")


def test_document_fields_come_from_the_title_and_cover(tmp_path: Path) -> None:
    path = directive_pdf(tmp_path / "test.pdf")
    directive = parse_pdf(path)
    assert directive.number == "099"
    assert directive.title == "Test Directive"
    assert directive.edition_date == date(2030, 5, 4)
    assert directive.source_url == (
        "https://static.aer.ca/prd/documents/directives/Directive099.pdf"
    )
    assert directive.sha256 == sha256(path.read_bytes()).hexdigest()


def test_contents_before_section_one_are_left_out(tmp_path: Path) -> None:
    contents = [
        Text(99, 100, "1 Introduction .... 1", "Arial"),
        Text(99, 130, "1.1 Purpose .... 7", "Arial"),
    ]
    page = [*INTRO, Text(99, 130, "Intro body."), *heading("1.1", "Purpose", 160)]
    path = build(tmp_path, contents, page, outline=[("1 Introduction", 2)])
    sections = parse_pdf(path).sections
    assert [s.section for s in sections] == ["1", "1.1"]
    assert not any("...." in box for s in sections for box in s.boxes)


def test_appendix_heading_makes_its_own_section(tmp_path: Path) -> None:
    page = [
        *INTRO,
        Text(72, 200, "Appendix 1", "Arial"),
        Text(150, 200, "Glossary", "Arial"),
    ]
    assert parse_pdf(build(tmp_path, page)).sections[-1] == Section(
        "Appendix 1", "Glossary", ()
    )


def test_text_belongs_to_the_heading_above_it_on_the_page(tmp_path: Path) -> None:
    page = [
        *INTRO,
        *heading("1.1", "Purpose", 160),
        *heading("1.2", "Scope", 300),
        Text(400, 250, "Side note."),
    ]
    found = boxes(parse_pdf(build(tmp_path, page)))
    assert found["1.1"] == ("Side note.",)
    assert found["1.2"] == ()


def test_lines_of_a_box_join_and_boxes_stay_apart(tmp_path: Path) -> None:
    page = [
        *INTRO,
        Text(99, 130, "The non-"),
        Text(99, 143, "development well."),
        Text(99, 220, "Second box."),
    ]
    assert boxes(parse_pdf(build(tmp_path, page)))["1"] == (
        "The non-development well.",
        "Second box.",
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("a\N{NO-BREAK SPACE} b\t c d", "a b c d"),
        ("  padded \n line  ", "padded line"),
        ("a six-\nmonth period", "a six-month period"),
        ("tap 1 -\nupstream", "tap 1 - upstream"),
        ("the AER-\nDirective", "the AER-Directive"),
        ("-\nitem", "- item"),
    ],
)
def test_normalize_joins_wraps_and_collapses_spaces(raw: str, expected: str) -> None:
    assert normalize(raw) == expected
    assert normalize(expected) == expected


# From x=99 this ends at 484, the page's right edge.
FULL = "x" * 70


@pytest.mark.parametrize(
    ("page", "expected"),
    [
        pytest.param(
            [Text(99, 130, FULL), Text(99, 147, "tail.")],
            (FULL + " tail.",),
            id="a wrapped line joins the one before",
        ),
        pytest.param(
            [
                Text(99, 130, FULL),
                Text(99, 147, "y" * 60),
                Text(99, 164, "z" * 30),
            ],
            (f"{FULL} {'y' * 60} {'z' * 30}",),
            id="a line that ends short for a long next word joins",
        ),
        pytest.param(
            [Text(99, 130, FULL), Text(99, 147, "Short."), Text(99, 164, "Next.")],
            (FULL + " Short.", "Next."),
            id="a short line ends its paragraph",
        ),
        pytest.param(
            [Text(99, 130, FULL), Text(99, 156, "Next.")],
            (FULL, "Next."),
            id="a wider gap starts a new paragraph",
        ),
        pytest.param(
            [Text(99, 130, FULL), Text(99, 147, "2) second")],
            (FULL, "2) second"),
            id="a list item does not join the line before",
        ),
        pytest.param(
            [Text(99, 130, "1) " + FULL[:67]), Text(117, 147, "tail.")],
            (f"1) {FULL[:67]} tail.",),
            id="a list items hanging indent joins it",
        ),
        pytest.param(
            [Text(99, 130, FULL), Text(117, 147, "tail.")],
            (FULL, "tail."),
            id="an indented line after plain text stays apart",
        ),
        pytest.param(
            [Text(99, 130, "Left cell"), Text(300, 130, FULL[:30])],
            ("Left cell", FULL[:30]),
            id="cells on one row stay apart",
        ),
        pytest.param(
            [Text(99, 130, FULL), Text(99, 147, "small", size=8)],
            (FULL, "small"),
            id="a different size stays apart",
        ),
        pytest.param(
            [Text(99, 130, FULL), Text(99, 147, "tail.", "Arial")],
            (FULL + " tail.",),
            id="a wrap into another font joins",
        ),
    ],
)
def test_only_wrapped_lines_join_into_one_paragraph(
    tmp_path: Path, page: list[Text], expected: tuple[str, ...]
) -> None:
    assert boxes(parse_pdf(build(tmp_path, [*INTRO, *page])))["1"] == expected


def test_a_small_bullet_does_not_stop_its_items_lines_joining(tmp_path: Path) -> None:
    # Directive 017 sets its bullets smaller than the text beside them.
    page = [
        *INTRO,
        Text(99, 130, "•", size=8),
        Text(103, 130, " " + "x" * 68),
        Text(103, 147, "tail."),
    ]
    assert boxes(parse_pdf(build(tmp_path, page)))["1"] == (f"• {'x' * 68} tail.",)


def test_a_paragraph_stays_split_at_a_page_break(tmp_path: Path) -> None:
    path = build(tmp_path, [*INTRO, Text(99, 720, FULL)], [Text(99, 70, "tail.")])
    assert boxes(parse_pdf(path))["1"] == (FULL, "tail.")


def test_table_boxes_read_row_by_row_from_the_left(tmp_path: Path) -> None:
    page = [
        *INTRO,
        Text(99, 130, "Bitumen wells in"),
        Text(99, 143, "any other area"),
        Text(300, 130, "None"),
        Text(450, 130, "Always"),
        Text(99, 175, "Crude oil wells in"),
        Text(99, 188, "any other area"),
        Text(300, 175, "Three days"),
        Text(450, 175, "Once"),
    ]
    assert boxes(parse_pdf(build(tmp_path, page)))["1"] == (
        "Bitumen wells in any other area",
        "None",
        "Always",
        "Crude oil wells in any other area",
        "Three days",
        "Once",
    )


def test_boxes_starting_within_three_points_form_one_row(tmp_path: Path) -> None:
    # The third starts within 3 pt of the second but not of the row's first.
    page = [
        *INTRO,
        Text(450, 130, "Right"),
        Text(300, 132.5, "Middle"),
        Text(99, 135, "Next row"),
    ]
    assert boxes(parse_pdf(build(tmp_path, page)))["1"] == (
        "Middle",
        "Right",
        "Next row",
    )


def test_lines_on_one_row_of_a_box_read_from_the_left(tmp_path: Path) -> None:
    # The wide first line makes the library treat all three as one box.
    page = [
        *INTRO,
        Text(99, 130, "Left cell and right cell share"),
        Text(99, 143, "non-"),
        Text(225.5, 142, "routine"),
    ]
    assert boxes(parse_pdf(build(tmp_path, page)))["1"] == (
        "Left cell and right cell share non-routine",
    )


def test_boxes_at_the_same_place_do_not_keep_the_order_they_came_in() -> None:
    first, second = (
        [
            _Line(
                page=1,
                box=box,
                top=100,
                x0=99,
                x1=130,
                lead=27,
                font="Times",
                size=11,
                text=text,
            )
        ]
        for box, text in enumerate(("Alpha", "Beta"))
    )
    assert _in_rows([second, first]) == _in_rows([first, second]) == [first, second]


def test_raised_digits_are_written_as_powers(tmp_path: Path) -> None:
    page = [
        *INTRO,
        Text(99, 130, "Limit is 10"),
        Text(160, 126, "3", size=7),
        Text(164, 130, " m"),
        Text(175, 126, "3", size=7),
    ]
    assert boxes(parse_pdf(build(tmp_path, page)))["1"] == ("Limit is 10^3 m^3",)


@pytest.mark.parametrize("raised", ["0.5", "1,", "1,2", "1, 2", "-1.2"])
def test_raised_decimals_and_footnote_lists_are_marked(
    tmp_path: Path, raised: str
) -> None:
    page = [*INTRO, Text(99, 130, "Limit"), Text(127, 126, raised, size=7)]
    assert boxes(parse_pdf(build(tmp_path, page)))["1"] == (f"Limit^{raised}",)


@pytest.mark.parametrize("raised", ["a", "1a", ",", ".5"])
def test_raised_text_that_is_not_a_number_is_left_alone(
    tmp_path: Path, raised: str
) -> None:
    page = [*INTRO, Text(99, 130, "Limit"), Text(127, 126, raised, size=7)]
    assert boxes(parse_pdf(build(tmp_path, page)))["1"] == (f"Limit{raised}",)


def test_a_space_set_with_a_raised_number_stays_after_it(tmp_path: Path) -> None:
    page = [
        *INTRO,
        Text(99, 130, "Limit"),
        Text(127, 126, "3 ", size=7),
        Text(134, 130, "m"),
    ]
    assert boxes(parse_pdf(build(tmp_path, page)))["1"] == ("Limit^3 m",)


def test_raised_symbols_are_left_alone(tmp_path: Path) -> None:
    page = [*INTRO, Text(99, 130, "Limit"), Text(127, 126, "*", size=7)]
    assert boxes(parse_pdf(build(tmp_path, page)))["1"] == ("Limit*",)


PIXELS = b"\x00\x80\xff"
# Beside the start of a line whose baseline is at 130.
NUMBER = Image(99, 121, PIXELS)
ITEM = Text(117, 130, "Common ownership.")


@pytest.fixture
def known_number(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(LIST_NUMBERS, sha256(PIXELS).hexdigest(), "7)")


@pytest.mark.usefixtures("known_number")
def test_a_list_number_drawn_as_an_image_starts_its_items_line(
    tmp_path: Path,
) -> None:
    page: list[Text | Image] = [*INTRO, ITEM, NUMBER, Text(117, 143, "More of it.")]
    assert boxes(parse_pdf(build(tmp_path, page)))["1"] == (
        "7) Common ownership. More of it.",
    )


def test_an_unknown_list_number_image_fails_naming_file_and_page(
    tmp_path: Path,
) -> None:
    # A new edition's bitmaps must not drop numbers without anyone noticing.
    path = build(tmp_path, [*INTRO, ITEM, NUMBER])
    with pytest.raises(ParseError, match=r"^test\.pdf: page 2: unknown list-number"):
        parse_pdf(path)


@pytest.mark.usefixtures("known_number")
def test_a_list_number_with_no_line_beside_it_fails(tmp_path: Path) -> None:
    path = build(tmp_path, [*INTRO, NUMBER, Text(117, 200, "Far below.")])
    with pytest.raises(ParseError, match=r"page 2: list number 7\) has no line"):
        parse_pdf(path)


@pytest.mark.parametrize(
    "image",
    [
        Image(99, 121, PIXELS, width=300),
        Image(99, 121, PIXELS, height=90),
        Image(300, 121, PIXELS),
        Image(99, 400, PIXELS),
    ],
    ids=["wide", "tall", "far from any line", "alone on its row"],
)
def test_images_unlike_a_list_number_are_ignored(tmp_path: Path, image: Image) -> None:
    page: list[Text | Image] = [*INTRO, ITEM, image]
    assert boxes(parse_pdf(build(tmp_path, page)))["1"] == ("Common ownership.",)


def test_outline_entry_without_a_heading_fails_naming_it(tmp_path: Path) -> None:
    path = build(tmp_path, INTRO, outline=[*OUTLINE, ("1.2 Missing", 1)])
    with pytest.raises(ParseError, match=r"1\.2"):
        parse_pdf(path)


def test_repeated_section_number_fails(tmp_path: Path) -> None:
    page = [
        *INTRO,
        *heading("1.1", "Purpose", 160),
        *heading("1.1", "Again", 220),
    ]
    with pytest.raises(ParseError, match=r"1\.1"):
        parse_pdf(build(tmp_path, page))


def test_blank_page_outline_entries_are_ignored(tmp_path: Path) -> None:
    path = build(tmp_path, INTRO, outline=[*OUTLINE, ("Blank Page", 1)])
    assert [s.section for s in parse_pdf(path).sections] == ["1"]


def test_pdf_without_outline_fails(tmp_path: Path) -> None:
    with pytest.raises(ParseError, match="outline"):
        parse_pdf(build(tmp_path, INTRO, outline=[]))


def test_pdf_without_release_date_fails(tmp_path: Path) -> None:
    with pytest.raises(ParseError, match="Release date"):
        parse_pdf(build(tmp_path, INTRO, cover=[Text(72, 100, "A cover")]))


def test_file_that_is_not_a_pdf_fails_naming_it(tmp_path: Path) -> None:
    path = tmp_path / "broken.pdf"
    path.write_bytes(b"hello")
    with pytest.raises(ParseError, match="broken.pdf"):
        parse_pdf(path)


@pytest.fixture(scope="module")
def venting() -> Directive:
    return parse_pdf(RAW / "Directive060.pdf")


@pytest.fixture(scope="module")
def measurement() -> Directive:
    return parse_pdf(RAW / "Directive017.pdf")


def headings(directive: Directive) -> dict[str, str]:
    return {s.section: s.heading for s in directive.sections}


@pytest.mark.test_slow
def test_real_release_dates_are_read(
    venting: Directive, measurement: Directive
) -> None:
    assert venting.edition_date == date(2026, 3, 27)
    assert measurement.edition_date == date(2026, 9, 28)


@pytest.mark.parametrize(
    ("fixture", "numbered", "appendices"),
    [("venting", 114, 3), ("measurement", 386, 9)],
)
@pytest.mark.test_slow
def test_real_files_yield_every_heading(
    request: pytest.FixtureRequest, fixture: str, numbered: int, appendices: int
) -> None:
    directive: Directive = request.getfixturevalue(fixture)
    found = [s.section.startswith("Appendix") for s in directive.sections]
    assert (found.count(False), found.count(True)) == (numbered, appendices)


@pytest.mark.test_slow
def test_real_heading_titles_are_whole(
    venting: Directive, measurement: Directive
) -> None:
    assert headings(venting)["2.3"] == "Notification Requirements"
    assert headings(venting)["3.2"] == ("Duration Limits Around Oil and Gas Well Tests")
    assert headings(venting)["Appendix 1"] == (
        "Definitions of Terms as Used in Directive 060"
    )
    assert headings(measurement)["7.4"] == (
        "Gas Multiwell Effluent Measurement Proration Batteries"
    )
    assert headings(measurement)["7.4.1.1"] == (
        "Well Measurement and Testing Decision Tree"
    )
    assert headings(measurement)["10.5.2"] == "Weigh Scales"


@pytest.mark.test_slow
def test_real_smaller_titles_are_read(measurement: Directive) -> None:
    assert headings(measurement)["7.4.1.3"] == "Record Keeping"
    assert headings(measurement)["8.3.1.1"] == (
        "Calculated Well Stream Compositional Analysis"
    )


@pytest.mark.test_slow
def test_real_section_with_a_two_digit_part_has_text(venting: Directive) -> None:
    assert boxes(venting)["7.10"]


@pytest.mark.test_slow
def test_real_running_footers_are_in_no_box(
    venting: Directive, measurement: Directive
) -> None:
    footer = re.compile(r"Venting \( ?March 2026\)|Operations \(September 2026\)")
    assert not [
        box
        for directive in (venting, measurement)
        for section in directive.sections
        for box in section.boxes
        if footer.search(box)
    ]


@pytest.mark.test_slow
def test_real_powers_are_marked(venting: Directive) -> None:
    assert any("m^3/d" in box for box in boxes(venting)["3.2"])


@pytest.mark.test_slow
def test_real_table_rows_stay_together(venting: Directive) -> None:
    text = " ".join("\n".join(boxes(venting)["3.2"]).split())
    position = 0
    for cell in (
        "Bitumen",
        "As per section 3.2(4)",
        "Crude oil",
        "72 hours as per section 3.2(1)(a)",
        "Condensate (condensate",
        "72 hours as per sections 3.2(1)(a) or (b)",
        "Dry coalbed methane, development",
        "120 hours",
        "Dry coalbed methane, non",
        "336 hours",
    ):
        position = text.find(cell, position)
        assert position >= 0, cell
        position += len(cell)
    # Cells joined as if one were the other's wrapped line.
    assert "Bitumen As per" not in "\n".join(boxes(venting)["3.2"])


@pytest.mark.test_slow
def test_real_values_in_one_box_keep_their_columns(measurement: Directive) -> None:
    # Upstream tap on the left, downstream on the right.
    text = " ".join(boxes(measurement)["4.3.6.2"])
    assert "N/A 1.0007 0.9981 0.9981" in text
    assert "31.175 31.179" in text


@pytest.mark.test_slow
def test_real_list_numbers_come_before_their_items(measurement: Directive) -> None:
    [section] = [s for s in measurement.sections if s.section == "5.5.3.1"]
    text = "\n".join(section.boxes)
    # As the section's "criteria listed in nos. 1 to 8" and "1 to 12" refer to them.
    items = [
        "1) Volumetric criteria",
        "2) All proration wells",
        "3) The gas and liquid phases",
        "4) Gas volumes received",
        "5) If the tied-in measured gas sources",
        "6) In the case of an oil battery or a gas proration",
        "7) In the case of an oil battery, the monthly liquid",
        "8) Oil or oil emulsion",
        "9) Single point measurement uncertainty",
        "10) EFM must be installed",
        "11) Gas proration factor targets",
        "12) Potential reservoir engineering",
    ]
    found = [text.find(item) for item in items]
    assert -1 not in found
    assert found == sorted(found)
    assert all(item == items[0] or "\n" + item in text for item in items)


@pytest.mark.parametrize(
    ("fixture", "section", "quote"),
    [
        (
            "venting",
            "6.3",
            "the AER may issue a regulatory response if another exceedance of the "
            "6-in-6 criterion",
        ),
        ("venting", "7.12.5", "may be subject to a regulatory response."),
        (
            "measurement",
            "4.3.3.1",
            "including EFM relating to AER-required production data submitted to "
            "Petrinex",
        ),
        (
            "measurement",
            "4.3.3.1",
            "flared, or vented as occurring at the location where the fuel use, "
            "flaring, or venting took place.",
        ),
        (
            "measurement",
            "7.5.4.2",
            "under the gas battery for gas wells and the oil battery for oil wells.",
        ),
    ],
)
@pytest.mark.test_slow
def test_real_quotes_across_line_wraps_are_valid(
    request: pytest.FixtureRequest, fixture: str, section: str, quote: str
) -> None:
    directive: Directive = request.getfixturevalue(fixture)
    chunks = [
        Passage(
            chunk_id=index,
            directive=directive.number,
            edition_date=directive.edition_date,
            section=chunk.section,
            heading=chunk.heading,
            text=chunk.text,
            score=1.0,
        )
        for index, chunk in enumerate(chunk_sections(directive.sections))
        if chunk.section == section
    ]
    assert any(
        citation_is_valid(Citation(chunk_id=c.chunk_id, quote=quote), chunks)
        for c in chunks
    )


@pytest.mark.test_slow
def test_real_paragraphs_normalize_to_themselves(
    venting: Directive, measurement: Directive
) -> None:
    assert not [
        box
        for directive in (venting, measurement)
        for section in directive.sections
        for box in section.boxes
        if normalize(box) != box
    ]


def images(item: object) -> Iterator[LTImage]:
    if isinstance(item, LTImage):
        yield item
    elif isinstance(item, LTContainer):
        for child in item:
            yield from images(child)


@pytest.mark.test_slow
def test_real_every_list_number_image_is_recovered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = RAW / "Directive017.pdf"
    # The text has its own "1)", so the images' labels get a mark to be counted by.
    for digest in LIST_NUMBERS:
        monkeypatch.setitem(LIST_NUMBERS, digest, "\N{SECTION SIGN}#")
    # Every image smaller than a few characters in this file is a list number.
    drawn = sum(
        image.width < 20 and image.height < 15
        for page in extract_pages(path)
        for image in images(page)
    )
    recovered = sum(
        text.count("\N{SECTION SIGN}#")
        for section in parse_pdf(path).sections
        for text in (section.heading, *section.boxes)
    )
    assert recovered == drawn == 218
