"""Splitting parsed sections into chunks."""

from dataclasses import replace
from random import Random

from copilot.chunks import (
    MAX_CHARS,
    OVERLAP_CHARS,
    Chunk,
    chunk_sections,
    tables_left,
)
from copilot.parse import Section, Table


def section(number: str, *boxes: str) -> Section:
    return Section(section=number, heading=f"Heading {number}", boxes=tuple(boxes))


def test_a_short_section_is_one_chunk() -> None:
    chunks = chunk_sections([section("1", "a", "b")])

    assert chunks == [Chunk(section="1", heading="Heading 1", text="a\nb")]


def test_a_section_without_text_makes_no_chunk() -> None:
    assert chunk_sections([section("1")]) == []


def test_long_sections_split_into_overlapping_slices() -> None:
    words = [f"w{n:04d}" for n in range(1700)]
    whole = " ".join(words)
    assert len(whole) >= 10_000

    chunks = chunk_sections([section("1", whole)])
    texts = [chunk.text for chunk in chunks]

    assert len(chunks) > 1
    assert all(len(text) <= MAX_CHARS for text in texts)
    assert all(text in whole for text in texts)
    assert set(word for text in texts for word in text.split()) == set(words)

    starts = [whole.index(text) for text in texts]
    ends = [start + len(text) for start, text in zip(starts, texts, strict=True)]
    for index in range(1, len(texts)):
        assert starts[index] < ends[index - 1]
        assert ends[index - 1] - starts[index] <= OVERLAP_CHARS


def test_a_split_prefers_a_box_boundary() -> None:
    first, second = "a" * 2000, "b" * 2000

    chunks = chunk_sections([section("1", first, second)])

    assert chunks[0].text == first


def test_a_split_prefers_a_sentence_end_to_a_space() -> None:
    text = " ".join(f"Sentence {n} ends here." for n in range(600))

    chunks = chunk_sections([section("1", text)])

    assert len(chunks) > 1
    assert all(chunk.text.endswith(".") for chunk in chunks[:-1])


def test_text_without_spaces_still_splits_within_the_limit() -> None:
    chunks = chunk_sections([section("1", "x" * 10_000)])

    assert all(len(chunk.text) <= MAX_CHARS for chunk in chunks)
    assert sum(len(chunk.text) for chunk in chunks) >= 10_000


def test_chunks_never_cross_sections() -> None:
    first = section("1", "alpha " * 1000)
    second = section("2", "beta " * 1000)

    chunks = chunk_sections([first, second])

    first_whole = "\n".join(first.boxes)
    second_whole = "\n".join(second.boxes)
    for chunk in chunks:
        owner = first_whole if chunk.section == "1" else second_whole
        assert chunk.text in owner


def test_a_split_after_a_double_space_still_overlaps_the_next_slice() -> None:
    text = "a" * 1000 + "  " + "b" * 5000

    chunks = chunk_sections([section("1", text)])

    assert chunks[0].text == "a" * 1000
    assert chunks[1].text.startswith("a" * 399)


def test_the_next_slice_starts_at_a_word_exactly_cut_minus_overlap() -> None:
    # Cut at 1001; the word at 601 is exactly 400 before it, and a nearer
    # word at 802 must not win.
    text = "a" * 600 + " " + "c" * 200 + " " + "e" * 199 + " " + "b" * 5000

    chunks = chunk_sections([section("1", text)])

    assert chunks[1].text.startswith("c" * 200 + " " + "e")


CAPTION = "Table 1. Notice periods"
HEADS = "Case\nNotice"


def prose(count: int) -> str:
    """Return a paragraph of ``count`` characters, full of places to cut."""
    return ("word " * count)[: count - 1] + "."


def group(name: str, length: int) -> list[str]:
    """Return a group of rows of ``length`` characters: its name and two cells."""
    half = (length - len(name) - 2) // 2
    return [name, name[0] * half, name[0] * (length - len(name) - 2 - half)]


def with_table(
    before: list[str],
    groups: list[list[str]],
    after: list[str],
    heads: str = HEADS,
    notes: tuple[str, ...] = (),
) -> Section:
    """Return a section with text around one table, marked as the parser does."""
    start = len(before)
    shown = [*before, CAPTION, *filter(None, heads.split("\n"))]
    headings, rows = start + 1, []
    for cells in groups:
        rows.append(len(shown))
        shown += cells
    end_of_rows = len(shown)
    shown += notes
    table = Table("1", start, headings, tuple(rows), end_of_rows, len(shown))
    return replace(section("1", *shown, *after), tables=(table,))


def texts(found: Section) -> list[str]:
    chunks = [chunk.text for chunk in chunk_sections([found])]
    assert all(0 < len(text) <= MAX_CHARS for text in chunks)
    return chunks


def test_a_table_that_fits_is_never_cut() -> None:
    cells = [group("Planned", 700), group("Emergency", 700)]
    table = "\n".join([CAPTION, HEADS, *cells[0], *cells[1]])

    chunks = texts(with_table([prose(2500)], cells, [prose(1000)]))

    assert len([text for text in chunks if table in text]) == 1
    others = [text for text in chunks if table not in text]
    assert others
    assert not any(
        cell in text for text in others for cell in (CAPTION, "Case", *sum(cells, []))
    )


def test_the_text_after_a_table_does_not_repeat_its_rows() -> None:
    cells = [group("Planned", 150), group("Emergency", 150)]
    after = prose(4000)

    first, second, *_ = texts(with_table([prose(2600)], cells, [after]))

    assert first.endswith(cells[1][-1])
    assert after.startswith(second)


def test_each_part_of_a_long_table_has_its_caption_and_headings() -> None:
    cells = [group(name, 1000) for name in ("Aa", "Bb", "Cc", "Dd", "Ee")]

    chunks = texts(with_table([], cells, [prose(1000)]))

    for rows in cells:
        [holding] = [text for text in chunks if rows[0] in text]
        assert holding.startswith(f"{CAPTION}\n{HEADS}\n")
        assert "\n".join(rows) in holding
        assert not any(rows[1][:20] in text for text in chunks if text != holding)
    assert len(chunks) < len(cells) + 1


def test_a_long_table_without_headings_repeats_its_caption() -> None:
    cells = [group(name, 1700) for name in ("Aa", "Bb", "Cc")]

    chunks = texts(with_table([], cells, [], heads=""))

    assert chunks == ["\n".join([CAPTION, *rows]) for rows in cells]


def test_footnotes_stay_with_a_table_when_they_fit() -> None:
    notes = ("* Weekends count.", "n" * 300)
    short = [group("Planned", 900)]
    long = [group(name, 1500) for name in ("Aa", "Bb", "Cc")]

    for cells in (short, long):
        chunks = texts(with_table([prose(1900)], cells, [prose(2000)], notes=notes))
        [last] = [text for text in chunks if cells[-1][-1] in text]
        assert "\n".join([cells[-1][-1], *notes]) in last


def test_footnotes_too_long_for_the_table_are_stored_after_it() -> None:
    notes = (prose(900), "* The last note.")
    cells = [group("Planned", 2700)]

    chunks = texts(with_table([], cells, [], notes=notes))

    assert chunks == ["\n".join([CAPTION, HEADS, *cells[0]]), "\n".join(notes)]


def test_a_lead_in_shares_a_chunk_with_the_table_it_introduces() -> None:
    cells = [group(name, 1300) for name in ("Aa", "Bb", "Cc", "Dd")]
    lead_in = prose(100)

    chunks = texts(with_table([lead_in], cells, []))

    assert chunks[0].startswith(f"{lead_in}\n{CAPTION}\n{HEADS}\nAa")
    assert len(chunks) == 2


def test_a_lead_in_that_does_not_fit_comes_before_the_table() -> None:
    cells = [group("Planned", 3100)]
    lead_in = prose(100)

    chunks = texts(with_table([lead_in], cells, []))

    assert chunks == [lead_in, "\n".join([CAPTION, HEADS, *cells[0]])]


def test_a_table_with_an_oversized_group_is_left_and_named() -> None:
    cells = [group("Planned", 3190), group("Emergency", 500)]
    found = with_table([prose(500)], cells, [prose(500)])

    assert tables_left([found]) == [
        "table 1 in section 1: a group of rows is longer than a chunk"
    ]
    assert chunk_sections([found]) == chunk_sections([replace(found, tables=())])


def test_an_unread_table_is_named() -> None:
    unread = replace(section("1", "a"), unread_tables=(("2", "no line closes it"),))
    fine = with_table([], [group("Planned", 100)], [])

    assert tables_left([unread, fine]) == ["table 2 in section 1: no line closes it"]


def test_any_mix_of_text_and_tables_keeps_every_rule() -> None:
    random = Random(0)
    for _ in range(300):
        cells = [
            group(f"{index}{'abcdefgh'[index]}", random.randint(10, 2500))
            for index in range(random.randint(1, 8))
        ]
        before = [prose(random.randint(1, 4000)) for _ in range(random.randint(0, 3))]
        notes = tuple(["* Note."] * random.randint(0, 3))
        found = with_table(before, cells, [prose(random.randint(1, 900))], notes=notes)

        chunks = texts(found)

        for rows in cells:
            whole = "\n".join(rows)
            [holding] = [text for text in chunks if whole in text]
            assert f"{CAPTION}\n{HEADS}\n" in holding[: holding.index(whole)]
        assert set(" ".join(found.boxes).split()) == set(" ".join(chunks).split())
