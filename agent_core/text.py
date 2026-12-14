"""Text helpers shared by every layer: folding, normalising, matching.

This file knows about scripts and symbols (Latin words, CJK characters,
operators), never about a particular language: every word list lives in
``locale/<code>.json``.
"""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

CJK = re.compile(r"[\u4e00-\u9fff]")
# Punctuation that carries no meaning, except a decimal point ("2.5"). "!" is here too: the ones that do mean something are rewritten first.
PUNCT = re.compile(r"(?<!\d)\.|\.(?!\d)|[?!,;:\"'()\[\]{}\uff0c\u3002\uff1f\uff01\u3001\uff1a\uff1b\u201c\u201d\u2018\u2019"
                   r"\uff08\uff09\u300a\u300b\u300c\u300d\u3010\u3011\u00b7]")
WORDS = re.compile(r"[\u4e00-\u9fff]+|[^\W_\u4e00-\u9fff]+")
# Whatever is neither a word nor a space once a question is normalised is a symbol. A symbol is never a
# filler: one that no rule used is reported as not understood, not dropped.
SYMBOLS = re.compile(r"(?:[^\w\s]|_)+")
NOT_EQUAL = "<>"                          # every way of writing "is not" as a symbol becomes this one token
_BANG = "[!\uff01]"
_REWRITES = (
    (re.compile(r"!=|=/=|\u2260|<>"), f" {NOT_EQUAL} "),
    (re.compile(_BANG + r"\s*<|\u226e"), " >= "),              # "not less than"
    (re.compile(_BANG + r"\s*>|\u226f"), " <= "),              # "not greater than"
    (re.compile(r"\u00ac"), f" {NOT_EQUAL} "),                  # the logical "not" sign
    # "!" directly before a word, a quote or a bracket ("!operating", "status:!operating"), or standing on
    # its own ("assets ! operating"), is "not". After a word and before a space ("great! which ...") it is
    # punctuation.
    (re.compile(_BANG + r"+(?=[\w\"'(\[{])|(?:(?<=\s)|^)" + _BANG + r"+(?=\s+\S)"), f" {NOT_EQUAL} "),
    (re.compile(r"\.{2,}|\u2026"), " ~ "),                      # "L3..L5"
    (re.compile(r"[\u2010-\u2015\u2212]"), "-"),                # every dash is a hyphen
    (re.compile(r"#(?=\s*\d)"), " "),                            # "#50031" is "50031"
    (re.compile(r"(?<![A-Za-z0-9_.])\.(?=\d)"), "0."),                # ".5" is 0.5, not 5
    (re.compile(r"\s*([<>=]+)\s*"), r" \1 "),                   # "health<50" reads like "health < 50"
)

rx = lru_cache(maxsize=None)(re.compile)   # the same few hundred patterns are used on every question


def fold(text) -> str:
    """Lowercase and strip accents, so an accented room name matches plain text."""
    text = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(c for c in text if not unicodedata.combining(c)).lower().strip()


@lru_cache(maxsize=4096)
def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", str(text or ""))        # full-width digits and points first
    for pattern, replacement in _REWRITES:   # before punctuation is dropped: "!" and "." carry meaning here
        text = pattern.sub(replacement, text)
    text = PUNCT.sub(" ", fold(text))
    return re.sub(r"\s+", " ", text).strip()


@lru_cache(maxsize=None)
def _pattern(alias: str) -> tuple[str, re.Pattern | None]:
    """Whole-word match for Latin aliases, substring match for CJK ones."""
    alias = normalize(alias)
    if not alias:
        return "", None
    if CJK.search(alias):
        return alias, re.compile(re.escape(alias))
    return alias, re.compile(r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])")


def mentions(text: str, alias: str):
    """The first place ``alias`` is mentioned in ``text`` (both normalised), or None."""
    plain, pattern = _pattern(alias)
    return pattern.search(text) if pattern and plain in text else None


def mentions_all(text: str, alias: str) -> list:
    plain, pattern = _pattern(alias)
    return list(pattern.finditer(text)) if pattern and plain in text else []


def stem(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def tokens(text: str, skip: frozenset = frozenset()) -> set[str]:
    """What a phrase is made of, order ignored: stemmed Latin words (minus ``skip``) and CJK character pairs."""
    words = {stem(w) for w in re.findall(r"[a-z0-9]+", text) if w not in skip}
    for run in re.findall(r"[\u4e00-\u9fff]+", text):
        words.update(a + b for a, b in zip(run, run[1:]))
    return words


class Cover:
    """Which characters of a question some rule or glossary entry has explained.

    Whatever is left at the end is what the agent did not understand, and it
    must say so instead of answering a wider question.
    """

    def __init__(self, text: str):
        self.text = text
        self.mask = bytearray(len(text))

    def take(self, *matches) -> None:
        for match in matches:
            if match is not None:
                self.span(match.start(), match.end())

    def span(self, start: int, end: int) -> None:
        self.mask[start:end] = b"\x01" * (end - start)

    def taken(self, start: int, end: int) -> bool:
        return any(self.mask[start:end])

    def rest(self) -> str:
        return "".join(" " if used else char for char, used in zip(self.text, self.mask))
