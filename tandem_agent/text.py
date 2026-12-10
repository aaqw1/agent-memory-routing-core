"""Text helpers shared by every layer: folding, normalising, matching."""
from __future__ import annotations

import re
import unicodedata

CJK = re.compile(r"[\u4e00-\u9fff]")
PUNCT = re.compile(r"[?!.,;:\"'()\[\]{}\uff0c\u3002\uff1f\uff01\u3001\uff1a\uff1b\u201c\u201d\u2018\u2019\uff08\uff09]")
STOPWORDS = {"what", "which", "is", "are", "the", "a", "an", "do", "does", "we", "i", "you", "of", "to", "me",
             "please", "s", "there", "any", "that", "it", "on", "in", "at", "have", "has", "can"}


def fold(text) -> str:
    """Lowercase and strip accents, so an accented room name matches plain text."""
    text = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(c for c in text if not unicodedata.combining(c)).lower().strip()


def normalize(text: str) -> str:
    text = PUNCT.sub(" ", fold(text))
    return re.sub(r"\s+", " ", text).strip()


def mentions(text: str, alias: str):
    """Whole-word match for latin aliases, substring match for Chinese ones."""
    alias = normalize(alias)
    if not alias:
        return None
    if CJK.search(alias):
        return re.search(re.escape(alias), text)
    return re.search(r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])", text)


def stem(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def tokens(text: str) -> set[str]:
    words = {stem(w) for w in re.findall(r"[a-z0-9]+", text) if w not in STOPWORDS}
    chars = CJK.findall(text)
    words.update(a + b for a, b in zip(chars, chars[1:]))
    return words
