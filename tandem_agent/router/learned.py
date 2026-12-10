"""Learned routes: phrasings solved before, approved through Eval."""
from __future__ import annotations

from typing import Any

from ..text import CJK, STOPWORDS, normalize, stem, tokens


class LearnedRoutes:
    """Phrasings solved before. A match rewrites the question into a canonical
    command that the router already understands. It never supplies an answer.

    Turns that end in a fallback are kept as candidates for a person to review;
    they are never used until a person approves them (see eval/).
    """

    def __init__(self, episodes: list[dict[str, Any]], threshold: float = 0.6):
        self.episodes = [e for e in episodes if e.get("enabled", True)]
        self.threshold = threshold

    def match(self, text: str) -> tuple[dict[str, Any], str, float] | None:
        words = tokens(text)
        best = None
        for episode in self.episodes:
            for phrase in episode.get("phrases", []):
                other = tokens(normalize(phrase))
                if not words or not other:
                    continue
                # Share of the episode phrase found in the question. Extra words
                # ("on L4") do not lower it: they are carried into the rewrite.
                score = len(words & other) / len(other)
                if score >= self.threshold and (best is None or score > best[2]):
                    best = (episode, phrase, score)
        return best

    @staticmethod
    def carried_words(text: str, phrase: str) -> str:
        """Words of the question the episode phrase does not cover ("on L4").

        They are appended to the rewrite so a matched episode can never drop a
        scope the user gave and silently widen the question.
        """
        if CJK.search(text):
            return text
        covered = tokens(normalize(phrase))
        return " ".join(w for w in text.split() if w not in STOPWORDS and stem(w) not in covered)
