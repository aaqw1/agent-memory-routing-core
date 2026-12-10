"""Semantic memory: what words mean in this facility."""
from __future__ import annotations

import re
from typing import Any

from ..text import fold, mentions

ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6,
            "1st": 1, "2nd": 2, "3rd": 3, "4th": 4, "5th": 5, "6th": 6}
CN_DIGITS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6}
LEVEL_NUMBER_PATTERNS = [
    r"(?<![a-z0-9])(?:level|floor|lvl|storey|story)\s*(\d{1,2})(?![a-z0-9])",
    r"(?<![a-z0-9])l(\d{1,2})(?![a-z0-9])",
    r"(?<![a-z0-9])(\d{1,2})(?:st|nd|rd|th)?\s*(?:floor|level|storey)",
    r"(?<![a-z0-9])(first|second|third|fourth|fifth|sixth)\s*(?:floor|level|storey)",
    "第?\\s*(\\d{1,2}|[一二三四五六])\\s*(?:楼|层)",
]


class SemanticMemory:
    """What words mean in this facility. Reviewed vocabulary, never facts."""

    def __init__(self, vocab: dict[str, Any], level_names: list[str]):
        self.vocab = vocab
        self.level_names = level_names

    def _lookup(self, section: str, text: str) -> tuple[str, str, re.Match] | None:
        """Longest alias wins, so 'not ready' beats 'ready'."""
        best: tuple[str, str, re.Match] | None = None
        for canonical, entry in (self.vocab.get(section) or {}).items():
            for alias in [canonical, *entry.get("aliases", [])]:
                hit = mentions(text, alias)
                if hit and (best is None or len(hit.group(0)) > len(best[2].group(0))):
                    best = (canonical, alias, hit)
        return best

    def label(self, section: str, canonical: str, lang: str = "en") -> str:
        entry = (self.vocab.get(section) or {}).get(canonical) or {}
        return entry.get(f"label_{lang}") or entry.get("label") or canonical

    def find_class(self, text: str):
        return self._lookup("asset_classes", text)

    def find_param(self, text: str):
        return self._lookup("parameters", text)

    def find_manufacturer(self, text: str):
        return self._lookup("manufacturers", text)

    def find_status(self, text: str) -> tuple[str, str, bool] | None:
        hit = self._lookup("status_values", text)
        if not hit:
            return None
        canonical, alias, match = hit
        before = text[: match.start()]
        negated = bool(re.search(r"(?:\bnot|\bnon|\bno longer|\bisn t|\baren t)\s*$", before)) or bool(
            re.search("[不没未非]\\s*在?\\s*$", before))
        return canonical, match.group(0), negated

    def has_any(self, section: str, text: str) -> str | None:
        for word in self.vocab.get(section) or []:
            if mentions(text, word):
                return word
        return None

    def find_gap(self, text: str) -> dict[str, Any] | None:
        for gap in self.vocab.get("known_gaps") or []:
            for word in gap.get("words", []):
                if mentions(text, word):
                    return {**gap, "word": word}
        return None

    def find_level(self, text: str) -> dict[str, Any] | None:
        """Resolve a level mention to one facility level, a group, or an unknown."""
        best = None
        for name in self.level_names:
            aliases = [name, *((self.vocab.get("level_aliases") or {}).get(name, []))]
            for alias in aliases:
                hit = mentions(text, alias)
                if hit and (best is None or len(hit.group(0)) > len(best[1])):
                    best = (name, hit.group(0))
        if best:
            return {"name": best[0], "alias": best[1]}
        for group, entry in (self.vocab.get("level_groups") or {}).items():
            for alias in entry.get("aliases", []):
                hit = mentions(text, alias)
                if hit:
                    return {"group": group, "members": entry["members"], "alias": hit.group(0)}
        for pattern in LEVEL_NUMBER_PATTERNS:
            hit = re.search(pattern, text)
            if not hit:
                continue
            raw = hit.group(1)
            number = ORDINALS.get(raw) or CN_DIGITS.get(raw) or int(raw)
            wanted = f"l{number}"
            for name in self.level_names:
                if fold(name) == wanted:
                    return {"name": name, "alias": hit.group(0)}
            members = [n for n in self.level_names if fold(n).startswith(wanted + " ")]
            if members:
                return {"group": f"L{number}", "members": members, "alias": hit.group(0)}
            return {"unknown": f"L{number}", "alias": hit.group(0)}
        return None
