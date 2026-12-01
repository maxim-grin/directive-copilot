"""Splitting parsed sections into chunks."""

from copilot.chunks import MAX_CHARS, OVERLAP_CHARS, Chunk, chunk_sections
from copilot.parse import Section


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
