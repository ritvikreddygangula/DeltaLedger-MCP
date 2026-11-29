import random
from itertools import pairwise

from src.quotes import normalize_for_match
from src.rag.chunking import CHUNK_OVERLAP, CHUNK_SIZE, chunk_text


def _sentences(n_chars: int, seed: int = 7) -> str:
    rng = random.Random(seed)
    words = ["tariff", "revenue", "risk", "the", "company", "may", "increase", "costs", "litigation"]
    out = []
    while sum(len(s) for s in out) < n_chars:
        out.append(" ".join(rng.choice(words) for _ in range(rng.randint(6, 30))).capitalize() + ".")
    return "\n\n".join(out)


def test_constants_match_the_plan():
    assert (CHUNK_SIZE, CHUNK_OVERLAP) == (2400, 500)


def test_chunks_respect_size():
    assert all(len(c) <= CHUNK_SIZE for c in chunk_text(_sentences(20_000)))


def test_consecutive_chunks_overlap_exactly():
    chunks = chunk_text(_sentences(20_000))
    assert len(chunks) > 5
    for a, b in pairwise(chunks):
        assert a[-CHUNK_OVERLAP:] == b[:CHUNK_OVERLAP]


def test_chunks_cover_the_whole_text():
    text = _sentences(20_000)
    chunks = chunk_text(text)
    rebuilt = chunks[0] + "".join(c[CHUNK_OVERLAP:] for c in chunks[1:])
    assert rebuilt == normalize_for_match(text)


def test_every_short_substring_lies_inside_one_chunk():
    norm = normalize_for_match(_sentences(30_000, seed=11))
    chunks = chunk_text(norm)
    rng = random.Random(3)
    for _ in range(300):
        length = rng.randint(20, CHUNK_OVERLAP)
        start = rng.randint(0, len(norm) - length)
        piece = norm[start:start + length]
        assert any(piece in c for c in chunks), (start, length)


def test_empty_text_gives_no_chunks():
    assert chunk_text("") == []
    assert chunk_text("  \n ") == []


def test_short_text_is_one_chunk():
    assert chunk_text("Item 3.\n\nNo  material legal proceedings.") == ["Item 3. No material legal proceedings."]
