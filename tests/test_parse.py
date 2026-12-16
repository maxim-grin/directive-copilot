"""Parsing directive PDFs into sections."""

import re
from collections.abc import Iterator, Sequence
from datetime import date
from hashlib import sha256
from itertools import pairwise
from pathlib import Path

import pytest
from pdf_fixture import Image, Rule, Text, directive_pdf, write_pdf
from pdfminer.high_level import extract_pages
from pdfminer.layout import LTContainer, LTImage

from copilot.chunks import chunk_sections, tables_left
from copilot.evals.__main__ import CASES
from copilot.evals.cases import load_cases
from copilot.evals.preflight import Corpus, check_targets
from copilot.grading import citation_is_valid
from copilot.graph import Citation
from copilot.parse import (
    LIST_NUMBERS,
    Directive,
    ParseError,
    Section,
    Table,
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
    *pages: Sequence[Text | Image | Rule],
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


def line(y: float) -> list[Rule]:
    """A table's line, drawn as one piece per column like the real ones."""
    return [Rule(99, 200, y), Rule(201, 540, y)]


def row(y: float, first: str, second: str = "", font: str = "Arial") -> list[Text]:
    """A table row: ``first`` in the first column, ``second`` in the next."""
    cells = ((105, first), (250, second))
    return [Text(x, y, text, font, 9) for x, text in cells if text]


def caption(y: float, text: str) -> list[Text]:
    return [Text(99, y, text, "Arial-Bold", 9)]


def head(y: float) -> list[Text | Rule]:
    """A table's heading row between its two lines, the first at ``y``."""
    return [*line(y), *row(y + 15, "Case", "Notice", "Arial-Bold"), *line(y + 25)]


def test_a_table_is_marked_with_its_parts(tmp_path: Path) -> None:
    page = [
        *INTRO,
        Text(99, 130, "Lead in."),
        *caption(160, "Table 1. Notice periods"),
        *head(170),
        *row(210, "Planned", "24 hours"),
        *row(230, "", "72 hours"),
        *row(250, "Emergency", "At once"),
        *row(270, "", "By phone"),
        *line(280),
        Text(99, 291, "* Weekends count.", "Arial", 8),
        Text(99, 312, "After the table."),
    ]
    [section] = parse_pdf(build(tmp_path, page)).sections
    assert section.boxes == (
        "Lead in.",
        "Table 1. Notice periods",
        "Case",
        "Notice",
        "Planned",
        "24 hours",
        "72 hours",
        "Emergency",
        "At once",
        "By phone",
        "* Weekends count.",
        "After the table.",
    )
    assert section.tables == (
        Table("1", start=1, headings=2, rows=(4, 7), notes=10, end=11),
    )
    assert section.unread_tables == ()


def test_a_table_takes_in_its_rows_on_the_next_page(tmp_path: Path) -> None:
    first = [*INTRO, *caption(680, "Table 2.1 Notice"), *head(690)]
    second = [
        *head(60),
        *row(100, "Planned", "24 hours"),
        *row(120, "Emergency", "At once"),
        *line(130),
        Text(99, 143, "After the table."),
    ]
    [section] = parse_pdf(build(tmp_path, first, second)).sections
    # The repeated headings are boxes 3 and 4, at the start of the first group.
    assert section.tables == (
        Table("2.1", start=0, headings=1, rows=(3, 7), notes=9, end=9),
    )
    assert section.boxes[3:10] == (
        "Case",
        "Notice",
        "Planned",
        "24 hours",
        "Emergency",
        "At once",
        "After the table.",
    )


def test_a_table_ends_where_the_next_page_starts_with_text(tmp_path: Path) -> None:
    first = [
        *INTRO,
        *caption(600, "Table 1. Notice"),
        *head(610),
        *row(650, "Planned", "24 hours"),
        *line(660),
    ]
    second = [
        Text(99, 70, "Between the tables."),
        *caption(100, "Table 2. Fees"),
        *head(110),
        *row(150, "Late", "None"),
        *line(160),
    ]
    [section] = parse_pdf(build(tmp_path, first, second)).sections
    assert section.boxes[5] == "Between the tables."
    assert section.tables == (
        Table("1", start=0, headings=1, rows=(3,), notes=5, end=5),
        Table("2", start=6, headings=7, rows=(9,), notes=11, end=11),
    )


def test_tables_one_after_the_other_stay_apart(tmp_path: Path) -> None:
    def table(y: float, title: str) -> list[Text | Rule]:
        return [
            *caption(y, title),
            *head(y + 10),
            *row(y + 50, "A", "B"),
            *line(y + 60),
        ]

    first = [*INTRO, *table(130, "Table 1. One"), *table(210, "Table 2. Two")]
    [section] = parse_pdf(build(tmp_path, first)).sections
    one, two = section.tables
    assert section.boxes[two.start] == "Table 2. Two"
    assert one.end <= two.start


def test_a_table_on_its_second_page_ends_before_the_next_caption(
    tmp_path: Path,
) -> None:
    first = [*INTRO, *caption(680, "Table 1. One"), *head(690)]
    second = [
        *line(60),
        *row(75, "A", "B"),
        *line(85),
        Text(99, 98, "Between the tables."),
        *caption(130, "Table 2. Two"),
        *head(140),
        *row(180, "C", "D"),
        *line(190),
    ]
    [section] = parse_pdf(build(tmp_path, first, second)).sections
    one, two = section.tables
    assert section.boxes[one.end] == "Between the tables."
    assert section.boxes[two.start] == "Table 2. Two"


def test_a_first_column_name_on_two_lines_starts_one_group(tmp_path: Path) -> None:
    page = [
        *INTRO,
        *caption(160, "Table 1. Notice"),
        *head(170),
        *row(210, "Repeat nonroutine", "Report it"),
        *row(224, "flaring"),
        *line(240),
    ]
    [section] = parse_pdf(build(tmp_path, page)).sections
    assert [t.rows for t in section.tables] == [(3,)]


def test_a_table_without_bold_headings_has_none(tmp_path: Path) -> None:
    page: list[Text | Rule] = [
        *INTRO,
        *caption(160, "Table 11.3 How to complete the report"),
        *line(170),
        Text(105, 186, "Sulphur In (t)", "Arial-Bold", 9),
        Text(250, 185, "Calculated.", "Arial", 9),
        *line(195),
        Text(105, 211, "Contact", "Arial-Bold", 9),
        Text(250, 210, "Enter a name.", "Arial", 9),
        *line(220),
        Text(99, 231, "Right under the table."),
    ]
    [section] = parse_pdf(build(tmp_path, page)).sections
    assert section.tables == (
        Table("11.3", start=0, headings=1, rows=(1, 3), notes=5, end=5),
    )
    assert section.boxes[5] == "Right under the table."


def test_text_that_only_names_a_table_is_not_one(tmp_path: Path) -> None:
    page: list[Text | Rule] = [
        *INTRO,
        Text(99, 130, "Table 1 outlines the scenarios."),
        *line(145),
        *row(170, "Table 54E", "2004"),
        *line(185),
    ]
    [section] = parse_pdf(build(tmp_path, page)).sections
    assert section.tables == ()
    assert section.unread_tables == ()


def test_an_unclear_table_is_named_with_the_reason(tmp_path: Path) -> None:
    page = [
        *INTRO,
        *caption(130, "Table 1. No lines"),
        *row(170, "A", "B"),
        *caption(250, "Table 2. No end"),
        *head(260),
        *row(300, "C", "D"),
        Text(99, 330, "Ordinary text."),
    ]
    [section] = parse_pdf(build(tmp_path, page)).sections
    assert section.tables == ()
    assert section.unread_tables == (
        ("1", "no line under its caption"),
        ("2", "no line closes it"),
    )
    assert section.boxes == (
        "Table 1. No lines",
        "A",
        "B",
        "Table 2. No end",
        "Case",
        "Notice",
        "C",
        "D",
        "Ordinary text.",
    )


def test_rows_above_a_centred_name_are_not_cut_from_it(tmp_path: Path) -> None:
    page: list[Text | Rule] = [*INTRO, *caption(160, "Table 1. Notice"), *head(170)]
    y = 210
    for name in ("Planned", "Emergency", "Nonroutine"):
        for cell in range(4):
            page += row(y, name if cell == 2 else "", f"{name}-{cell}")
            y += 20
        page += line(y - 12)
    [section] = parse_pdf(build(tmp_path, page)).sections
    assert [t.rows for t in section.tables] == [(3,)]


def test_names_at_the_top_of_their_rows_start_groups_between_lines(
    tmp_path: Path,
) -> None:
    page: list[Text | Rule] = [*INTRO, *caption(160, "Table 1. Notice"), *head(170)]
    y = 210
    for name in ("Planned", "Emergency"):
        for cell in range(3):
            page += row(y, name if cell == 0 else "", f"{name}-{cell}")
            y += 20
        page += line(y - 12)
    [section] = parse_pdf(build(tmp_path, page)).sections
    assert [t.rows for t in section.tables] == [(3, 7)]


def test_a_table_drawn_with_whole_lines_is_one_group(tmp_path: Path) -> None:
    page: list[Text | Rule] = [
        *INTRO,
        *caption(160, "Table 1. Notice"),
        Rule(99, 540, 170),
        *row(185, "Case", "Notice", "Arial-Bold"),
        Rule(99, 540, 195),
        *row(210, "Planned", "24 hours"),
        *row(230, "", "72 hours"),
        *row(250, "Emergency", "At once"),
        Rule(99, 540, 260),
    ]
    [section] = parse_pdf(build(tmp_path, page)).sections
    assert [t.rows for t in section.tables] == [(3,)]


LONG_CAPTION = [
    *caption(250, "Table 2. Notice for emergencies at"),
    Text(99, 261, "facilities that burn gas and at", "Arial-Bold", 9),
    Text(99, 272, "every other site", "Arial-Bold", 9),
]


def test_a_caption_of_three_lines_ends_the_table_before_it(tmp_path: Path) -> None:
    page = [
        *INTRO,
        *caption(130, "Table 1. One"),
        *head(140),
        *row(180, "A", "B"),
        *line(190),
        Text(99, 220, "Ordinary paragraph."),
        *LONG_CAPTION,
        *head(282),
        *row(322, "C", "D"),
        *line(332),
    ]
    [section] = parse_pdf(build(tmp_path, page)).sections
    one, two = section.tables
    assert section.boxes[one.end] == "Ordinary paragraph."
    assert section.boxes[two.start].startswith("Table 2. Notice")
    assert section.unread_tables == ()


def test_a_caption_without_a_line_ends_the_table_before_it(tmp_path: Path) -> None:
    page = [
        *INTRO,
        *caption(130, "Table 1. One"),
        *head(140),
        *row(180, "A", "B"),
        *line(190),
        *caption(220, "Table 2. Two"),
        *row(260, "C", "D"),
        *line(270),
    ]
    [section] = parse_pdf(build(tmp_path, page)).sections
    [one] = section.tables
    assert section.boxes[one.end] == "Table 2. Two"
    assert section.unread_tables == (("2", "no line under its caption"),)


def test_a_bold_cell_that_names_a_table_does_not_end_its_own(tmp_path: Path) -> None:
    page = [
        *INTRO,
        *caption(130, "Table 1. One"),
        *head(140),
        Text(105, 180, "Table 5 sites", "Arial-Bold", 9),
        Text(250, 180, "Yearly", "Arial", 9),
        *line(190),
        *row(205, "Others", "Never"),
        *line(215),
    ]
    [section] = parse_pdf(build(tmp_path, page)).sections
    assert [(t.number, t.end) for t in section.tables] == [("1", 7)]


def unread(tmp_path: Path, *pages: Sequence[Text | Image | Rule]) -> list[str]:
    """Return why Table 1 is unread, after checking that no table is marked."""
    sections = parse_pdf(build(tmp_path, *pages)).sections
    assert not [t for s in sections for t in s.tables]
    return [reason for s in sections for _, reason in s.unread_tables]


ONE = [*INTRO, *caption(130, "Table 1. One"), *head(140), *row(180, "A", "B")]


def test_a_table_with_ordinary_text_inside_is_unread(tmp_path: Path) -> None:
    page = [
        *ONE,
        *line(190),
        Text(99, 220, "Ordinary paragraph."),
        *line(250),
        *row(265, "C", "D"),
        *line(275),
    ]
    assert unread(tmp_path, page) == ["ordinary text between its lines"]


def test_a_table_ends_before_the_next_heading(tmp_path: Path) -> None:
    first = [
        *ONE,
        *line(190),
        Text(99, 220, "Ordinary paragraph."),
        *heading("1.1", "Scope", 260),
        Text(99, 290, "Scope body."),
    ]
    second: list[Text | Rule] = [*line(60), *row(75, "C", "D"), *line(85)]
    section, _ = parse_pdf(build(tmp_path, first, second)).sections
    [table] = section.tables
    assert section.boxes[table.end] == "Ordinary paragraph."


OPEN = "rows may follow its last line"


def test_a_table_without_a_line_under_its_last_row_is_unread(tmp_path: Path) -> None:
    assert unread(tmp_path, [*ONE, *line(190), *row(205, "C", "D")]) == [OPEN]


def test_a_table_that_goes_on_without_a_line_is_unread(tmp_path: Path) -> None:
    second: list[Text | Rule] = [*row(75, "C", "D"), *line(85)]
    assert unread(tmp_path, [*ONE, *line(190)], second) == [OPEN]


def test_a_table_that_goes_on_with_other_edges_is_unread(tmp_path: Path) -> None:
    second: list[Text | Rule] = [
        Rule(99, 400, 60),
        *row(75, "C", "D"),
        Rule(99, 400, 85),
    ]
    assert unread(tmp_path, [*ONE, *line(190)], second) == [OPEN]


def test_a_line_in_the_bottom_margin_closes_a_table(tmp_path: Path) -> None:
    page = [
        *INTRO,
        *caption(680, "Table 1. One"),
        *head(690),
        *row(730, "A", "B"),
        *line(745),
    ]
    [section] = parse_pdf(build(tmp_path, page)).sections
    assert [(t.notes, t.end) for t in section.tables] == [(5, 5)]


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


def tables(directive: Directive) -> dict[str, tuple[Section, Table]]:
    return {t.number: (s, t) for s in directive.sections for t in s.tables}


@pytest.mark.test_slow
def test_real_tables_are_all_marked(venting: Directive, measurement: Directive) -> None:
    assert [*tables(venting)] == ["1", "2", "3", "4", "5", "6", "7"]
    last = {2: 2, 4: 5, 5: 6, 6: 3, 7: 1, 8: 3, 11: 3, 12: 4, 14: 9}
    assert [*tables(measurement)] == [
        f"{chapter}.{n}" for chapter in last for n in range(1, last[chapter] + 1)
    ]


@pytest.mark.parametrize(
    ("fixture", "number", "ending"),
    [
        ("venting", "1", "AER field centre"),
        ("venting", "2", "request"),
        ("venting", "3", "reduce the frequency of such incidents."),
        ("venting", "7", "Triannually"),
        ("measurement", "8.3", "Initial"),
        ("measurement", "11.3", "email address."),
        ("measurement", "14.5", "2004"),
    ],
)
@pytest.mark.test_slow
def test_real_tables_end_where_they_should(
    request: pytest.FixtureRequest, fixture: str, number: str, ending: str
) -> None:
    section, table = tables(request.getfixturevalue(fixture))[number]
    assert section.boxes[table.notes - 1].endswith(ending)


@pytest.mark.test_slow
def test_real_row_groups_start_at_the_first_column(
    venting: Directive, measurement: Directive
) -> None:
    section, table = tables(venting)["3"]
    names = [section.boxes[row] for row in table.rows]
    assert names[:3] == [
        "Partial equipment outage",
        "Planned",
        "Emergency†† or plant upset",
    ]
    assert names[3].startswith("Repeat nonroutine")
    assert len(names) == 4

    section, table = tables(venting)["2"]
    assert len(table.rows) == 7
    assert section.boxes[table.rows[0]].startswith("Gas")

    section, table = tables(measurement)["11.3"]
    assert len(table.rows) == 22
    assert section.boxes[table.rows[0]] == "How and When to Submit"


def chunk_texts(directive: Directive, section: str) -> list[str]:
    return [c.text for c in chunk_sections(directive.sections) if c.section == section]


@pytest.mark.test_slow
def test_real_tables_left_as_they_are(
    venting: Directive, measurement: Directive
) -> None:
    # A new line here is a table whose rows can be cut off from its caption. Look at
    # it and fix the rules, or pin the line if the owner agrees. Tables 1, 2 and 3 of
    # Directive 060 may never be pinned.
    assert tables_left(venting.sections) == []
    assert tables_left(measurement.sections) == []


@pytest.mark.test_slow
def test_real_notification_table_is_never_split(venting: Directive) -> None:
    [holding] = [c for c in chunk_texts(venting, "2.3") if "0.5 km radius" in c]
    for part in ("Table 1.", "within 1.5 km radius", "within 3 km radius"):
        assert part in holding


@pytest.mark.parametrize(
    ("fixture", "number"),
    [("venting", "2"), ("venting", "3"), ("measurement", "11.3")],
)
@pytest.mark.test_slow
def test_real_long_tables_repeat_what_gives_rows_meaning(
    request: pytest.FixtureRequest, fixture: str, number: str
) -> None:
    directive = request.getfixturevalue(fixture)
    section, table = tables(directive)[number]
    chunks = chunk_texts(directive, section.section)
    top = "\n".join(section.boxes[table.start : table.rows[0]])
    for start, end in pairwise([*table.rows, table.notes]):
        rows = "\n".join(section.boxes[start:end])
        [holding] = [chunk for chunk in chunks if rows in chunk]
        assert top in holding[: holding.index(rows)]


@pytest.mark.test_slow
def test_real_field_names_stay_with_their_instructions(measurement: Directive) -> None:
    section, table = tables(measurement)["11.3"]
    chunks = chunk_texts(measurement, section.section)
    ends = [(a, b - 1) for a, b in pairwise([*table.rows, table.notes])]
    pairs = [(section.boxes[first], section.boxes[last]) for first, last in ends]
    assert len(pairs) == 22
    assert pairs[-1][0] == "Contact"
    assert pairs[-1][1].endswith("email address.")
    for name, instruction in pairs:
        assert any(name in chunk and instruction in chunk for chunk in chunks)


@pytest.mark.test_slow
def test_real_chunks_keep_every_box(venting: Directive, measurement: Directive) -> None:
    for directive in (venting, measurement):
        for section in directive.sections:
            chunks = chunk_texts(directive, section.section)
            lost = [box for box in section.boxes if not any(box in c for c in chunks)]
            assert not lost, section.section


@pytest.mark.test_slow
def test_real_chunks_hold_every_expected_section(
    venting: Directive, measurement: Directive
) -> None:
    # The cases are frozen. If this fails, tell the owner; do not edit them.
    sections: dict[tuple[str, str], list[str]] = {}
    for directive in (venting, measurement):
        for chunk in chunk_sections(directive.sections):
            key = (directive.number, chunk.section)
            sections.setdefault(key, []).append(chunk.text)
    check_targets(load_cases(CASES)[0], Corpus({}, sections))
