"""Cuts a filing section into overlapping passages for retrieval.

Consecutive chunks overlap by exactly CHUNK_OVERLAP characters. That makes
one guarantee verify_quote relies on: any passage up to CHUNK_OVERLAP
characters long lies whole inside at least one chunk, so a quote can be
checked against single chunks and never straddles a boundary.
"""

from ..quotes import normalize_for_match

CHUNK_SIZE = 2400
CHUNK_OVERLAP = 500
# How far back from the size limit to look for a sentence end to cut at.
_SENTENCE_WINDOW = 300


def chunk_text(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    t = normalize_for_match(text)
    chunks: list[str] = []
    start = 0
    while t:
        end = min(start + size, len(t))
        if end < len(t):
            cut = t.rfind(". ", start + size - _SENTENCE_WINDOW, end)
            if cut != -1:
                end = cut + 1
        chunks.append(t[start:end])
        if end >= len(t):
            break
        start = end - overlap
    return chunks
