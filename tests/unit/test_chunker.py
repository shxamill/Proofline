import random
from string import ascii_letters

import pytest

from ingestion.chunker import CHARS_PER_TOKEN, chunk_text


def random_text(seed: int) -> str:
    rng = random.Random(seed)
    parts = []
    for _ in range(rng.randint(1, 120)):
        # Random letters, so each word is unique and can be located without ambiguity.
        parts.append("".join(rng.choices(ascii_letters, k=rng.choice([8, 8, 8, 12, 300]))))
        parts.append(rng.choice([" ", " ", " ", "\n", ". ", ".\n", "\n\n"]))
    return "".join(parts)


@pytest.mark.parametrize("seed", range(200))
def test_chunks_are_exact_bounded_and_lose_nothing(seed):
    text = random_text(seed)
    chunks = chunk_text(text, max_tokens=20, overlap_tokens=seed % 20)

    position = 0
    covered = 0
    for chunk in chunks:
        start = text.find(chunk.text, position)
        assert start != -1, "every chunk is an exact slice of the text, in order"
        assert len(chunk.text) <= 20 * CHARS_PER_TOKEN
        assert not text[covered:start].strip(), "no text is skipped between chunks"
        assert start + len(chunk.text) > covered, "every chunk adds something new"
        position, covered = start, start + len(chunk.text)
    assert not text[covered:].strip(), "the end of the text is included"


def test_short_text_is_one_chunk():
    [chunk] = chunk_text("One sentence. Another sentence.")
    assert chunk.text == "One sentence. Another sentence."
    assert (chunk.start_line, chunk.end_line) == (1, 1)


def test_blank_text_has_no_chunks():
    assert chunk_text(" \n\n ") == []


def test_neighbouring_chunks_overlap_by_whole_sentences():
    text = "Aaaa aaaa aaaa. Bbbb bbbb bbbb. Cccc cccc cccc. Dddd dddd dddd."
    chunks = chunk_text(text, max_tokens=12, overlap_tokens=4)
    assert [chunk.text for chunk in chunks] == [
        "Aaaa aaaa aaaa. Bbbb bbbb bbbb. Cccc cccc cccc.",
        "Cccc cccc cccc. Dddd dddd dddd.",
    ]


def test_prefers_to_cut_between_paragraphs():
    text = "Aaaa aaaa aaaa. Bbbb bbbb bbbb.\n\nCccc cccc cccc. Dddd dddd dddd."
    chunks = chunk_text(text, max_tokens=13, overlap_tokens=0)
    assert [chunk.text for chunk in chunks] == [
        "Aaaa aaaa aaaa. Bbbb bbbb bbbb.",
        "Cccc cccc cccc. Dddd dddd dddd.",
    ]


def test_records_line_numbers():
    chunks = chunk_text("Line one.\nLine two.\n\nLine four.", max_tokens=5, overlap_tokens=0)
    assert [(c.text, c.start_line, c.end_line) for c in chunks] == [
        ("Line one.\nLine two.", 1, 2),
        ("Line four.", 4, 4),
    ]


@pytest.mark.parametrize(("size", "overlap"), [(10, 10), (10, -1), (0, 0)])
def test_rejects_impossible_sizes(size, overlap):
    with pytest.raises(ValueError):
        chunk_text("text", size, overlap)
