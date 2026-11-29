"""One definition of "the same text" for every verbatim check.

The verifier (does a finding's excerpt really appear in the filing?), the
chunker (which stores passages in this form) and verify_quote (is this quote
in the filings?) all compare text through normalize_for_match, so a quote
that passes one check passes them all.
"""

import re

# Typographic characters filings use that people type differently.
_FOLD = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"})
_WHITESPACE = re.compile(r"\s+")  # \s includes the non-breaking space


def normalize_for_match(text: str) -> str:
    return _WHITESPACE.sub(" ", text.translate(_FOLD)).strip()


def contains_quote(text: str, quote: str) -> bool:
    return normalize_for_match(quote) in normalize_for_match(text)
