"""Split a section of text (a PDF page or a file) into overlapping, searchable chunks.

Two rules make chunks safe to use as evidence:

1. A chunk is always an exact slice of the section: ``text[start:end]``. Nothing is
   reworded or re-joined, so a quote taken from a chunk also exists in the section.
2. A chunk never crosses into another section, so it always has exactly one location.
"""

import re
from dataclasses import dataclass

# A real tokenizer depends on the model. Four characters per token is the usual
# rough estimate for English, and a chunk size does not need to be exact.
CHARS_PER_TOKEN = 4

_PARAGRAPH_BREAK = re.compile(r"\n\s*\n")
_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+")
_LINE_BREAK = re.compile(r"\n")


@dataclass(frozen=True)
class Chunk:
    text: str
    start_line: int  # 1-based, counted within the section
    end_line: int


@dataclass(frozen=True)
class _Sentence:
    start: int
    end: int
    starts_paragraph: bool


def chunk_text(
    text: str, max_tokens: int = 500, overlap_tokens: int = 80, by_line: bool = False
) -> list[Chunk]:
    """Pack whole sentences into chunks, repeating a little text between neighbours.

    Code has no sentences, so ``by_line`` packs whole lines instead.
    """
    if not 0 <= overlap_tokens < max_tokens:
        raise ValueError("overlap_tokens must be at least 0 and smaller than max_tokens")
    max_chars = max_tokens * CHARS_PER_TOKEN
    overlap_chars = overlap_tokens * CHARS_PER_TOKEN

    sentences = _split_sentences(text, max_chars, _LINE_BREAK if by_line else _SENTENCE_BREAK)
    chunks = []
    first = 0  # first sentence in this chunk
    fresh = 0  # first sentence that no earlier chunk contains
    while fresh < len(sentences):
        # Take as many sentences as fit.
        stop = fresh + 1
        while stop < len(sentences) and _length(sentences, first, stop + 1) <= max_chars:
            stop += 1
        if stop < len(sentences):
            stop = _prefer_paragraph_end(sentences, first, fresh, stop, max_chars)
        chunks.append(_make_chunk(text, sentences[first].start, sentences[stop - 1].end))

        # Step back over the last few sentences so the next chunk repeats them,
        # but only while the next new sentence still fits beside them.
        first = fresh = stop
        while (
            fresh < len(sentences)
            and first > 0
            and sentences[fresh - 1].end - sentences[first - 1].start <= overlap_chars
            and _length(sentences, first - 1, fresh + 1) <= max_chars
        ):
            first -= 1
    return chunks


def _length(sentences: list[_Sentence], first: int, stop: int) -> int:
    return sentences[stop - 1].end - sentences[first].start


def _prefer_paragraph_end(
    sentences: list[_Sentence], first: int, fresh: int, stop: int, max_chars: int
) -> int:
    """Cut at the last paragraph end, unless that leaves the chunk less than half full."""
    for candidate in range(stop, fresh, -1):
        if _length(sentences, first, candidate) < max_chars / 2:
            break
        if sentences[candidate].starts_paragraph:
            return candidate
    return stop


def _split_sentences(text: str, max_chars: int, separator: re.Pattern) -> list[_Sentence]:
    sentences = []
    for paragraph_start, paragraph_end in _spans(_PARAGRAPH_BREAK, text, 0, len(text)):
        starts_paragraph = True
        for start, end in _spans(separator, text, paragraph_start, paragraph_end):
            # A "sentence" can be a huge table or a line of minified code.
            while end - start > max_chars:
                cut = start + max_chars
                space = text.rfind(" ", start + 1, cut)
                if space != -1:
                    cut = space
                sentences.append(_Sentence(start, cut, starts_paragraph))
                starts_paragraph = False
                start = cut
                while start < end and text[start].isspace():
                    start += 1
            if start < end:
                sentences.append(_Sentence(start, end, starts_paragraph))
                starts_paragraph = False
    return sentences


def _spans(separator: re.Pattern, text: str, start: int, end: int):
    """Yield the (start, end) of each non-blank piece between separators."""
    for match in separator.finditer(text, start, end):
        if text[start : match.start()].strip():
            yield start, match.start()
        start = match.end()
    if text[start:end].strip():
        yield start, end


def _make_chunk(text: str, start: int, end: int) -> Chunk:
    return Chunk(
        text=text[start:end],
        start_line=text.count("\n", 0, start) + 1,
        end_line=text.count("\n", 0, end) + 1,
    )
