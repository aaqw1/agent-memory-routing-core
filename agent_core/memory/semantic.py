"""Semantic memory: what words mean in this facility."""
from __future__ import annotations

import re
from typing import Any

from ..text import fold, mentions_all, normalize, rx

ALIAS_SECTIONS = ("asset_classes", "parameters", "status_values", "manufacturers")


class SemanticMemory:
    """What words mean in this facility. Reviewed glossary, never facts.

    Every lookup returns the matches it used, so the router can tell which
    words of a question were explained and which were not.
    """

    def __init__(self, vocab: dict[str, Any], level_names: list[str], level_number_format: str = "L{n}"):
        self.vocab = vocab
        self.level_names = level_names
        self.level_number_format = level_number_format

    # ------------------------------------------------------------- glossary
    def lookup(self, section: str, text: str, skip: tuple = ()) -> tuple[str, list[re.Match]] | None:
        """The term of ``section`` mentioned in ``text``: longest alias wins ("not ready" beats "ready").

        Returns the canonical term and every mention of it. Mentions of another
        term of the same section are left alone, so they surface as unknown.
        """
        best: tuple[int, str] | None = None
        found: dict[str, list[re.Match]] = {}
        for canonical, entry in (self.vocab.get(section) or {}).items():
            if canonical in skip:
                continue
            for alias in [canonical, *entry.get("aliases", [])]:
                for hit in mentions_all(text, alias):
                    found.setdefault(canonical, []).append(hit)
                    if best is None or hit.end() - hit.start() > best[0]:
                        best = (hit.end() - hit.start(), canonical)
        return (best[1], found[best[1]]) if best else None

    def words(self, section: str, text: str) -> list[re.Match]:
        """Every mention of any word of a flat word list (asset_words, room_words)."""
        return [hit for word in self.vocab.get(section) or [] for hit in mentions_all(text, word)]

    def label(self, section: str, canonical: str, lang: str = "en") -> str:
        entry = (self.vocab.get(section) or {}).get(canonical) or {}
        return entry.get(f"label_{lang}") or entry.get("label") or canonical

    def short(self, param: str, value: Any, lang: str = "en") -> str:
        """One property in a list line: the pack's short form ("12 yrs left"), else "label value"."""
        entry = (self.vocab.get("parameters") or {}).get(param) or {}
        template = entry.get(f"short_{lang}") or entry.get("short")
        return template.format(value) if template else f"{self.label('parameters', param, lang)} {value}"

    def mentions_of(self, section: str, canonical: str, text: str) -> list[re.Match]:
        entry = (self.vocab.get(section) or {}).get(canonical) or {}
        return [hit for alias in [canonical, *entry.get("aliases", [])] for hit in mentions_all(text, alias)]

    def numeric(self, param: str | None) -> bool:
        return bool(param and ((self.vocab.get("parameters") or {}).get(param) or {}).get("numeric"))

    def plausible(self, param: str, number: float) -> bool:
        """Is ``number`` a value this parameter can take? "before 2015" is not a remaining life."""
        low, high = ((self.vocab.get("parameters") or {}).get(param) or {}).get("range") or (None, None)
        return (low is None or number >= low) and (high is None or number <= high)

    def unit_words(self) -> dict[str, list[str]]:
        """Unit word -> the numeric parameters it can measure; the first is implied when none is named."""
        out: dict[str, list[str]] = {}
        for param, entry in (self.vocab.get("parameters") or {}).items():
            for word in entry.get("unit_words", []):
                out.setdefault(normalize(word), []).append(param)
        return out

    def reserved(self, word: str) -> str | None:
        """A word the pack already uses for something other than a glossary term."""
        word = normalize(word)
        if word in {normalize(w) for w in self.vocab.get("filler_words") or []}:
            return "a filler word of this pack"
        if word in {normalize(w) for entry in self.vocab.get("rankings") or [] for w in entry.get("words", [])}:
            return "a ranking word"
        if word in self.unit_words():
            return "a unit word"
        return None

    def find_gap(self, text: str) -> dict[str, Any] | None:
        for gap in self.vocab.get("known_gaps") or []:
            for word in gap.get("words", []):
                hits = mentions_all(text, word)
                if hits:
                    return {**gap, "word": word, "match": hits[0]}
        return None

    def taken_by(self, word: str) -> str | None:
        """Where ``word`` already means something, so Eval cannot teach it a second meaning."""
        word = normalize(word)
        for section in ALIAS_SECTIONS:
            for canonical, entry in (self.vocab.get(section) or {}).items():
                if word in {normalize(a) for a in [canonical, *entry.get("aliases", [])]}:
                    return f"{section} / {canonical}"
        for name in self.level_names:
            if word in {normalize(a) for a in [name, *(self.vocab.get("level_aliases") or {}).get(name, [])]}:
                return f"level / {name}"
        for group, entry in (self.vocab.get("level_groups") or {}).items():
            if word in {normalize(a) for a in entry.get("aliases", [])}:
                return f"level group / {group}"
        for section in ("asset_words", "room_words"):
            if word in {normalize(w) for w in self.vocab.get(section) or []}:
                return section
        for gap in self.vocab.get("known_gaps") or []:
            if word in {normalize(w) for w in gap.get("words", [])}:
                return f"known gap / {gap.get('id', '')}"
        return None

    def part_of(self, word: str, section: str, term: str) -> str | None:
        """A name of something else that contains ``word``: "mechanical" is in "Calder Mechanical"."""
        names = [(s, canonical, name) for s in ALIAS_SECTIONS for canonical, entry in (self.vocab.get(s) or {}).items()
                 for name in [canonical, *entry.get("aliases", [])]]
        names += [("level_aliases", level, name) for level in self.level_names
                  for name in [level, *(self.vocab.get("level_aliases") or {}).get(level, [])]]
        names += [("level_groups", group, name) for group, entry in (self.vocab.get("level_groups") or {}).items()
                  for name in entry.get("aliases", [])]
        for owner, canonical, name in names:
            if (owner, canonical) != (section, term) and mentions_all(normalize(name), word):
                return name
        return None

    # ----------------------------------------------------------------- levels
    def find_levels(self, text: str, languages) -> list[dict[str, Any]]:
        """Every level mention, in reading order: a level, a group of levels, or an unknown one.

        Each item carries its ``span`` in ``text``. Longer mentions win over the
        shorter ones they contain; a level name beats a number pattern.
        """
        found: list[tuple[int, int, int, str, Any]] = []   # start, end, priority, kind, value
        for name in self.level_names:
            for alias in [name, *((self.vocab.get("level_aliases") or {}).get(name, []))]:
                found += [(m.start(), m.end(), 0, "name", name) for m in mentions_all(text, alias)]
        for group, entry in (self.vocab.get("level_groups") or {}).items():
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
                members = list((self.vocab.get("level_groups") or {})[value]["members"])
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
