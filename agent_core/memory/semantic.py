"""Semantic memory: what words mean in this facility."""
from __future__ import annotations

import re
from typing import Any

from ..text import mentions_all, normalize


class SemanticMemory:
    """What words mean in this facility. Reviewed glossary, never facts.

    Every lookup returns the matches it used, so the router can tell which
    words of a question were explained and which were not.

    Which sections a glossary has is the domain's (``Domain.semantic``):
    ``alias_sections`` hold terms with other names (``{term: {"aliases": [...]}}``),
    ``word_sections`` are flat word lists. Some sections are the same in every
    domain: ``parameters`` (fields, with ``numeric``, ``range``, ``unit_words``),
    ``rankings``, ``known_gaps`` and ``filler_words``.
    """

    def __init__(self, vocab: dict[str, Any], alias_sections: tuple = (), word_sections: tuple = ()):
        self.vocab = vocab
        self.alias_sections = tuple(alias_sections)
        self.word_sections = tuple(word_sections)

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
        """Every mention of any word of a flat word list (one of ``word_sections``)."""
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

    def names(self) -> list[tuple[str, str, list[str]]]:
        """Every name each term goes by, as (section, term, names), in the order a clash is reported."""
        return [(section, canonical, [canonical, *entry.get("aliases", [])])
                for section in self.alias_sections for canonical, entry in (self.vocab.get(section) or {}).items()]

    def kind(self, section: str) -> str:
        """How a clash names the section a term is in."""
        return section

    def taken_by(self, word: str) -> str | None:
        """Where ``word`` already means something, so Eval cannot teach it a second meaning."""
        word = normalize(word)
        for section, canonical, names in self.names():
            if word in {normalize(a) for a in names}:
                return f"{self.kind(section)} / {canonical}"
        for section in self.word_sections:
            if word in {normalize(w) for w in self.vocab.get(section) or []}:
                return section
        for gap in self.vocab.get("known_gaps") or []:
            if word in {normalize(w) for w in gap.get("words", [])}:
                return f"known gap / {gap.get('id', '')}"
        return None

    def part_of(self, word: str, section: str, term: str) -> str | None:
        """A name of something else that contains ``word``: "mechanical" is in "Calder Mechanical"."""
        for owner, canonical, names in self.names():
            for name in names:
                if (owner, canonical) != (section, term) and mentions_all(normalize(name), word):
                    return name
        return None
