"""Learned routes: phrasings solved before, approved through Eval."""
from __future__ import annotations

import re
from typing import Any

from ..text import CJK, normalize

_PIECES = re.compile(r"[a-z0-9]+|[^\sa-z0-9]+")


class LearnedRoutes:
    """Phrasings solved before. A match rewrites the question into a canonical
    command that the rules already understand. It never supplies an answer.

    A phrasing matches only when ALL of its content words are in the question,
    in the same order, with nothing but fillers between them. Sharing most of
    the words is not a match: "anything near the end of the building" is not
    "anything near end of life", and "the floor with the top units" is not
    "the top floor". A negation is a content word, so a phrasing taught with
    "not" never matches a question without it.

    A match is still only a candidate. ``route.read`` applies it when the words
    of the question it does not cover are themselves understood (a level, a
    room, a filter) and carry no negation; otherwise the rules read the
    question as it was asked.
    """

    def __init__(self, episodes: list[dict[str, Any]], skip: frozenset = frozenset()):
        self.all_episodes = episodes
        self.episodes = [e for e in episodes if e.get("enabled", True)]
        self.skip = skip

    def next_id(self) -> str:
        numbers = [int(m.group(1)) for e in self.all_episodes if (m := re.fullmatch(r"r(\d+)", str(e.get("id", ""))))]
        return f"r{max(numbers, default=0) + 1:02d}"

    def add(self, episode: dict[str, Any]) -> None:
        self.all_episodes.append(episode)
        self.episodes.append(episode)

    def remove(self, episode: dict[str, Any]) -> None:
        self.all_episodes.remove(episode)
        self.episodes.remove(episode)

    def content(self, text: str) -> list[str]:
        """The content words of a normalised text, in order: no fillers, symbols kept.

        Words are compared as they are written. Singular and plural can mean
        different things ("the worst unit" asks for one), so a phrasing that
        should match both is listed twice.
        """
        return [piece for piece in _PIECES.findall(text) if piece not in self.skip]

    def match(self, text: str, phrase: str) -> str | None:
        """If ``phrase`` is contained in ``text``, the words of ``text`` it does not cover ("on L4"); else None."""
        phrase = normalize(phrase)
        if CJK.search(phrase):
            # CJK has no word spaces: the phrasing must appear as it is, spaces aside.
            compact = re.sub(r"\s+", "", phrase)
            found = re.search(r"\s*".join(map(re.escape, compact)), text)
            return None if not found else f"{text[:found.start()]} {text[found.end():]}".strip()
        wanted = self.content(phrase)
        pieces = self.content(text)
        if not wanted:
            return None
        for start in range(len(pieces) - len(wanted) + 1):
            if pieces[start:start + len(wanted)] == wanted:
                return " ".join(pieces[:start] + pieces[start + len(wanted):])
        return None

    def candidates(self, text: str) -> list[tuple[dict[str, Any], str, str]]:
        """(episode, phrase, carried words) for every phrasing contained in the question, most specific first."""
        found: list[tuple[int, int, dict[str, Any], str, str]] = []
        for order, episode in enumerate(self.episodes):
            best: tuple[int, str, str] | None = None
            for phrase in episode.get("phrases", []):
                carried = self.match(text, phrase)
                size = len(re.sub(r"\s+", "", normalize(phrase)))
                if carried is not None and (best is None or size > best[0]):
                    best = (size, phrase, carried)
            if best:
                found.append((best[0], order, episode, best[1], best[2]))
        found.sort(key=lambda f: (-f[0], f[1]))
        return [(episode, phrase, carried) for _, _, episode, phrase, carried in found]
