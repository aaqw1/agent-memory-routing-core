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

    def __init__(self, episodes: list[dict[str, Any]], skip: frozenset = frozenset(),
                 linking: frozenset = frozenset()):
        self.linking = linking          # small words that change a meaning: "back from repair", "back for repair"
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

    def match(self, text: str, phrase: str) -> tuple[str, str] | None:
        """If ``phrase`` is contained in ``text``, what stands before and after it; else None.

        Both sides are returned as written, fillers included: the "to" of
        "what is down on L2 to L4" is a filler in most places and a range here.
        """
        phrase = normalize(phrase)
        if CJK.search(phrase):
            # CJK has no word spaces: the phrasing must appear as it is, spaces aside.
            compact = re.sub(r"\s+", "", phrase)
            found = re.search(r"\s*".join(map(re.escape, compact)), text)
            return None if not found else (text[:found.start()].strip(), text[found.end():].strip())
        wanted = self.content(phrase)
        pieces = [m for m in _PIECES.finditer(text) if m.group(0) not in self.skip]
        if not wanted:
            return None
        for start in range(len(pieces) - len(wanted) + 1):
            part = pieces[start:start + len(wanted)]
            if [m.group(0) for m in part] == wanted and self._links(text[part[0].start():part[-1].end()], wanted) \
                    == self._links(phrase, wanted):
                return text[:part[0].start()].strip(), text[part[-1].end():].strip()
        return None

    def _links(self, text: str, wanted: list[str]) -> list[str]:
        """The linking words between the first and the last content word of a phrasing."""
        words = text.split()
        inside = words[words.index(wanted[0]) if wanted[0] in words else 0:]
        return [word for word in inside if word in self.linking]

    def candidates(self, text: str) -> list[tuple[dict[str, Any], str, str, str]]:
        """(episode, phrase, text before, text after) for every phrasing in the question, most specific first."""
        found: list[tuple[int, int, dict[str, Any], str, tuple[str, str]]] = []
        for order, episode in enumerate(self.episodes):
            best: tuple[int, str, tuple[str, str]] | None = None
            for phrase in episode.get("phrases", []):
                around = self.match(text, phrase)
                size = len(re.sub(r"\s+", "", normalize(phrase)))
                if around is not None and (best is None or size > best[0]):
                    best = (size, phrase, around)
            if best:
                found.append((best[0], order, episode, best[1], best[2]))
        found.sort(key=lambda f: (-f[0], f[1]))
        return [(episode, phrase, *around) for _, _, episode, phrase, around in found]
