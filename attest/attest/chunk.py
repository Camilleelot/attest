"""Splitting documents into retrievable chunks, keeping offsets intact.

Chunking is a tuning knob that quietly sets the ceiling on recall: too small and
evidence gets cut in half (the SPLIT failure in the README taxonomy), too large
and the embedding averages away the one sentence that mattered. It is exposed
as a parameter so the eval can sweep it rather than guess.
"""

from __future__ import annotations

import re

from .corpus import Chunk, Document

_PARAGRAPH_BREAK = re.compile(r"\n\s*\n")


def chunk_document(
    document: Document,
    *,
    target_chars: int = 900,
    overlap_chars: int = 150,
) -> list[Chunk]:
    """Group paragraphs into chunks of roughly `target_chars`.

    Paragraph boundaries are respected — a paragraph is never split across two
    chunks unless it alone exceeds the target, in which case it is broken on
    sentence boundaries. Consecutive chunks overlap by `overlap_chars` of
    trailing text so evidence straddling a boundary survives in at least one.
    """
    if target_chars <= 0:
        raise ValueError("target_chars must be positive")
    if overlap_chars < 0 or overlap_chars >= target_chars:
        raise ValueError("overlap_chars must be non-negative and smaller than target_chars")

    spans = _paragraph_spans(document.text)
    chunks: list[Chunk] = []
    buffer: list[tuple[int, int]] = []
    buffer_len = 0

    def flush() -> None:
        nonlocal buffer, buffer_len
        if not buffer:
            return
        start = buffer[0][0]
        end = buffer[-1][1]
        chunks.append(_make_chunk(document, len(chunks), start, end))
        # Carry the tail of this chunk into the next one.
        if overlap_chars:
            carry_start = max(start, end - overlap_chars)
            buffer = [(carry_start, end)]
            buffer_len = end - carry_start
        else:
            buffer = []
            buffer_len = 0

    for start, end in spans:
        length = end - start
        if length > target_chars:
            flush()
            for sub_start, sub_end in _sentence_spans(document.text, start, end, target_chars):
                chunks.append(_make_chunk(document, len(chunks), sub_start, sub_end))
            buffer, buffer_len = [], 0
            continue

        if buffer_len + length > target_chars:
            flush()

        buffer.append((start, end))
        buffer_len += length

    flush()

    # The trailing flush can leave a chunk that is nothing but carried-over
    # overlap, duplicating text already indexed. Drop it.
    if len(chunks) > 1 and chunks[-1].text in chunks[-2].text:
        chunks.pop()

    return chunks


def chunk_all(
    documents: list[Document],
    *,
    target_chars: int = 900,
    overlap_chars: int = 150,
) -> list[Chunk]:
    chunks: list[Chunk] = []
    for document in documents:
        chunks.extend(
            chunk_document(
                document, target_chars=target_chars, overlap_chars=overlap_chars
            )
        )
    return chunks


def _make_chunk(document: Document, ordinal: int, start: int, end: int) -> Chunk:
    return Chunk(
        id=f"{document.id}#{ordinal:03d}",
        doc_id=document.id,
        doc_title=document.title,
        ordinal=ordinal,
        text=document.text[start:end].strip(),
        char_start=start,
        char_end=end,
    )


def _paragraph_spans(text: str) -> list[tuple[int, int]]:
    """(start, end) offsets of each paragraph, skipping blank runs."""
    spans: list[tuple[int, int]] = []
    cursor = 0
    for match in _PARAGRAPH_BREAK.finditer(text):
        if match.start() > cursor:
            spans.append((cursor, match.start()))
        cursor = match.end()
    if cursor < len(text):
        spans.append((cursor, len(text)))
    return [(s, e) for s, e in spans if text[s:e].strip()]


def _sentence_spans(
    text: str, start: int, end: int, target_chars: int
) -> list[tuple[int, int]]:
    """Break an oversized paragraph on sentence ends, packing to target_chars."""
    boundaries = [start]
    for match in re.finditer(r"(?<=[.!?])\s+", text[start:end]):
        boundaries.append(start + match.end())
    boundaries.append(end)

    spans: list[tuple[int, int]] = []
    span_start = boundaries[0]
    for boundary in boundaries[1:]:
        if boundary - span_start >= target_chars:
            spans.append((span_start, boundary))
            span_start = boundary
    if span_start < end:
        spans.append((span_start, end))
    return spans
