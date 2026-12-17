"""The glossary of a building: its sections, and its levels.

A level has no glossary entry of its own. Its names come from the facility
(``facility.json``, or ``levels`` in ``pack.json``), its other names from
``level_aliases``, and groups of levels ("ground floor" = three blocks) from
``level_groups``.
"""
from __future__ import annotations

import re
from typing import Any

from agent_core.memory.semantic import SemanticMemory
from agent_core.text import fold, mentions_all, rx

ALIAS_SECTIONS = ("asset_classes", "parameters", "status_values", "manufacturers")
WORD_SECTIONS = ("asset_words", "room_words")
LEVEL_ALIASES = "level_aliases"
LEVEL_GROUPS = "level_groups"


class BuildingGlossary(SemanticMemory):
    def __init__(self, vocab: dict[str, Any], level_names: list[str], level_number_format: str = "L{n}"):
        super().__init__(vocab, ALIAS_SECTIONS, WORD_SECTIONS)
        self.level_names = level_names
        self.level_number_format = level_number_format

    @classmethod
    def load(cls, vocab: dict[str, Any], meta: dict[str, Any], facility: dict[str, Any] | None) -> "BuildingGlossary":
        level_names = [level["name"] for level in (facility or {}).get("levels", [])] or meta.get("levels", [])
        return cls(vocab, level_names, meta.get("level_number_format", "L{n}"))

    def names(self) -> list[tuple[str, str, list[str]]]:
        return super().names() \
            + [(LEVEL_ALIASES, name, [name, *(self.vocab.get(LEVEL_ALIASES) or {}).get(name, [])])
               for name in self.level_names] \
            + [(LEVEL_GROUPS, group, list(entry.get("aliases", [])))
               for group, entry in (self.vocab.get(LEVEL_GROUPS) or {}).items()]

    def kind(self, section: str) -> str:
        return {LEVEL_ALIASES: "level", LEVEL_GROUPS: "level group"}.get(section, section)

    # ----------------------------------------------------------------- levels
    def find_levels(self, text: str, languages) -> list[dict[str, Any]]:
        """Every level mention, in reading order: a level, a group of levels, or an unknown one.

        Each item carries its ``span`` in ``text``. Longer mentions win over the
        shorter ones they contain; a level name beats a number pattern.
        """
        found: list[tuple[int, int, int, str, Any]] = []   # start, end, priority, kind, value
        for name in self.level_names:
            for alias in [name, *((self.vocab.get(LEVEL_ALIASES) or {}).get(name, []))]:
                found += [(m.start(), m.end(), 0, "name", name) for m in mentions_all(text, alias)]
        for group, entry in (self.vocab.get(LEVEL_GROUPS) or {}).items():
            for alias in entry.get("aliases", []):
                found += [(m.start(), m.end(), 1, "group", group) for m in mentions_all(text, alias)]
        for lang in languages.all:
            for index, pattern in enumerate(lang.data.get("level_patterns", [])):
                for m in rx(r"(?<![a-z0-9])" + pattern).finditer(text):
                    raw = m.group(1)
                    number = lang.numbers.get(raw) or int(raw)
                    start = m.end() - len(m.group(0).lstrip())   # a pattern may begin with optional space
                    found.append((start, m.end(), 2 + index, "number", number))
        found.sort(key=lambda f: (f[0] - f[1], f[2], f[0]))
        kept: list[tuple[int, int, int, str, Any]] = []
        for item in found:
            if all(item[1] <= k[0] or item[0] >= k[1] for k in kept):
                kept.append(item)
        out = []
        for start, end, _, kind, value in sorted(kept):
            said = text[start:end]
            if kind == "name":
                out.append({"kind": "name", "name": value, "said": said, "span": (start, end)})
            elif kind == "group":
                members = list((self.vocab.get(LEVEL_GROUPS) or {})[value]["members"])
                out.append({"kind": "group", "group": value, "members": members, "said": said, "span": (start, end)})
            else:
                out.append({**self._level_by_number(value), "said": said, "span": (start, end)})
        return out

    def _level_by_number(self, number: int) -> dict[str, Any]:
        """Level 3 -> the pack's own name for it, by its number format, else by the number in the name."""
        label = self.level_number_format.format(n=number)
        wanted = fold(label)
        exact = [n for n in self.level_names if fold(n) == wanted]
        if exact:
            return {"kind": "name", "name": exact[0]}
        members = [n for n in self.level_names if fold(n).startswith(wanted + " ")]
        if not members:
            members = [n for n in self.level_names
                       if [int(d) for d in re.findall(r"\d+", n)][:1] == [number]]
        if len(members) == 1:
            return {"kind": "name", "name": members[0]}
        if members:
            return {"kind": "group", "group": label, "members": members}
        return {"kind": "unknown", "label": label}
