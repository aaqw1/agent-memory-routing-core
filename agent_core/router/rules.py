"""Deterministic router: question -> entities -> intent.

No model is involved. Three kinds of words are read, each from its own place:

- language words (question words, pronouns, negations, comparisons): ``locale/``
- site words (terms, parameters, values, places): the pack's glossary
- phrasings learned through Eval: the pack's routes (see ``learned.py``)

Reading is split between the core and the pack's domain. A ``Reader`` holds the
steps every domain reads the same way: identifiers, a known gap, parameters,
thresholds, rankings and limits, the language's flags and pronouns, and the
words nothing explained. A domain's reader adds its own steps (for buildings:
levels, rooms, classes, status; ``domains/aec/reader.py``) and runs them all in
the order its words need. ``decide`` asks the domain which handler answers
(``Domain.pick``) and keeps the checks that refuse.

Two checks stand between a question and an answer, and both refuse rather than
guess:

1. Every word a rule uses is marked as explained (``Cover``). Content left
   over is ``Parsed.unknown``: "which units were recalled" is not answered
   with the whole inventory.
2. Everything that was understood must also be USED by the handler that would
   answer (``Domain.uses``). "is 50031 on L2" understands the level, but looking
   up 50031 would ignore it, so it is not answered as a lookup.
"""
from __future__ import annotations

import re
from dataclasses import MISSING, dataclass, field, fields
from functools import lru_cache
from typing import Any

from ..text import CJK, Cover, mentions_all, normalize, rx

NUMBER = r"\d{1,7}(?:\.\d{1,3})?(?![\d.])"
NEVER_BLOCKED = ("fallback", "help", "known_gap")


def _plain(value: Any) -> Any:
    """A value as something that can be compared and hashed: lists and dicts as tuples, sets as frozensets."""
    if isinstance(value, dict):
        return tuple((key, _plain(item)) for key, item in sorted(value.items(), key=lambda kv: str(kv[0])))
    if isinstance(value, (list, tuple)):
        return tuple(_plain(item) for item in value)
    if isinstance(value, (set, frozenset)):
        return frozenset(_plain(item) for item in value)
    return value


@dataclass
class Parsed:
    """What a question says, as the core reads it. A domain's reader adds its own fields in a subclass.

    A field a domain adds counts by default: when the reader set it (it differs from its default, so 0 and
    False count) it is a slot of the same name (a handler must name it in ``Domain.uses``, or the question
    is refused), it is part of ``signature``, and ``dropped`` reports a meaning that loses or changes it.
    A field declared with ``field(compare=False)`` is the reader's own bookkeeping and counts for none of
    these. A domain overrides them to say more.
    """

    norm: str
    ids: list[tuple[str, str]] = field(default_factory=list)   # (field, value)
    param: str | None = None
    threshold: tuple | None = None              # (field, op, number)
    sort: tuple | None = None                   # (field, direction)
    limit: int | None = None
    gap: dict | None = None
    flags: set[str] = field(default_factory=set)
    said: dict[str, str] = field(default_factory=dict)   # slot -> the words that filled it
    unknown: list[str] = field(default_factory=list)     # content nothing explained
    unused: list[str] = field(default_factory=list)      # words understood that the handler would ignore
    blocked: str = ""                                    # "" | "unknown" | "unused" | "referent"
    partial: str = ""                                    # the handler that matched before it was blocked
    hits: list[dict[str, str]] = field(default_factory=list)   # semantic trace

    SIGNATURE_FLAGS = frozenset({"where", "count", "set", "one", "every", "same"})
    # Eval, refusing a taught meaning that drops part of the question: "say the same ... in the meaning too".
    KEEP_WORDS = "place, number or name"

    def own_fields(self) -> list[str]:
        """The fields a domain's subclass adds to the core's, bookkeeping (``compare=False``) left out."""
        core = {f.name for f in fields(Parsed)}
        return [f.name for f in fields(self) if f.name not in core and f.compare]

    def own_said(self) -> list[str]:
        """The domain's own fields the reader set: those that differ from their default."""
        out, own = [], set(self.own_fields())
        for f in fields(self):
            if f.name in own:
                default = f.default_factory() if f.default_factory is not MISSING else \
                    (None if f.default is MISSING else f.default)
                if _plain(getattr(self, f.name)) != _plain(default):
                    out.append(f.name)
        return out

    @property
    def has_filter(self) -> bool:
        return bool(self.threshold or self.sort)

    @property
    def negation_read(self) -> bool:
        """Did the reading use a negation the question holds ("not operating")?"""
        return False

    def slots(self) -> set[str]:
        """What the question carries that an answer must do something with."""
        out = {name for name, present in (
            ("ids", self.ids), ("one", "one" in self.flags), ("set", "set" in self.flags),
            ("threshold", self.threshold), ("ranking", self.sort)) if present}
        self._param_slot(out)
        return out | set(self.own_said())

    def _param_slot(self, out: set[str]) -> None:
        # A parameter is used up when it is what a condition or a ranking is about.
        if self.param and self.param not in ((self.threshold or [None])[0], (self.sort or [None])[0]):
            out.add("param")

    def signature(self) -> tuple:
        """How the question was read, as plain values: equal signatures give equal answers."""
        return (tuple(self.ids), self.param, self.threshold, self.sort, self.limit, (self.gap or {}).get("id"),
                tuple(sorted(self.flags & self.SIGNATURE_FLAGS)),
                *(_plain(getattr(self, name)) for name in self.own_fields()))

    def dropped(self, theirs: "Parsed") -> str:
        """What this reading understood and ``theirs`` no longer says, or says differently; "" when nothing
        is lost (see ``route.dropped``)."""
        for name in ("param", "threshold", "sort", "limit"):
            if getattr(self, name) is not None and getattr(self, name) != getattr(theirs, name):
                return f"it changes or drops what the question said ({name})"
        if self.ids and set(self.ids) != set(theirs.ids):
            return "it changes which items the question named"
        for name in self.own_said():
            if _plain(getattr(self, name)) != _plain(getattr(theirs, name, None)):
                return f"it changes or drops what the question said ({name})"
        if not (self.flags & {"set", "one"}) <= theirs.flags:
            return "it drops the reference to the earlier answer"
        return ""


def alternation(words: list[str]) -> str:
    return _joined(tuple(words))


@lru_cache(maxsize=None)
def _joined(words: tuple[str, ...]) -> str:
    return "|".join(re.escape(normalize(w)) for w in sorted(words, key=len, reverse=True) if normalize(w))


def has_word(text: str, words: frozenset) -> bool:
    """Is one of ``words`` in ``text``, as a whole word (a CJK one anywhere)?"""
    return bool(words & set(text.split())) or any(CJK.search(word) and word in text for word in words)


def connects(text: str, words: frozenset, langs) -> bool:
    """Is ``text`` one of ``words``, give or take fillers ("to the", "and on")?"""
    if text in words:
        return True
    if not has_word(text, words):
        return False
    for word in sorted(words, key=len, reverse=True):
        if CJK.search(word):
            text = text.replace(word, " ", 1)
    return not langs.unknown_words(" ".join(piece for piece in text.split() if piece not in words))


def ends_with(text: str, words: frozenset) -> bool:
    """Does ``text`` end with one of ``words``, as a whole word (a CJK one needs no space before it)?"""
    last = (text.split() or [""])[-1]
    return last in words or any(CJK.search(word) and last.endswith(word) for word in words)


def _ranks_by(norm: str, param: tuple[int, int], rank: re.Match, nouns: list[tuple[int, int]], langs) -> bool:
    """Is the named parameter what the ranking goes by, or what is asked about the one it finds?

    "lowest remaining life" and "worst units by remaining life" rank by it;
    "the remaining life of the worst unit" asks for it.
    """
    if param[0] >= rank.end():
        between = norm[rank.end():param[0]]
        return not any(rank.end() <= start < param[0] for start, _ in nouns) \
            or ends_with(between, langs.words("rank_by"))
    return not langs.words("belongs_to") & set(norm[param[1]:rank.start()].split())


class Reader:
    """Reads one question into a ``Parsed``. Each method is one step, and ``read`` runs them in order.

    A domain's reader (``Domain.reader``) subclasses this: it adds the steps for its own words and
    runs every step in the order its words need. The order matters: a step skips the words an earlier
    one took (``cover``), and it is the order of the trace (``hits``) and of the words reported as not
    understood or not used.

    Items are what a list answer lists (for buildings: assets). A domain says which words name them
    (``item_words``) and where the question names them (``named``, ``nouns``); pronouns, "all", "one"
    and sums are read against those.
    """

    parsed_class = Parsed
    items_here = "the items named in this question"     # the trace, for "all items and their status"

    def __init__(self, norm: str, pack):
        self.norm, self.pack = norm, pack
        self.sem, self.langs, self.meta = pack.semantic, pack.languages, pack.meta
        self.p = self.parsed_class(norm=norm)
        self.cover = Cover(norm)
        self.extra_unknown: list[str] = []
        self.id_spans: list[tuple[int, int, str]] = []
        self.lists = self.langs.words("list_words")
        self.asks_where = [m.span() for lang in self.langs.all for phrase in lang.flags.get("where", [])
                           for m in mentions_all(norm, phrase)]
        self.named: list[tuple[int, int]] = []          # where the question names items: a term or an item word
        self.nouns: list[tuple[int, int]] = []          # the item nouns, for "one" and for rankings
        self.pronouns: list[tuple[int, int, str]] = []
        self.kept: list[tuple[int, int, str]] = []      # the language flags read, with where they stand
        self.everything: list[int] = []                 # where "all" ends

    def read(self) -> Parsed:
        """The steps of a domain with no words of its own."""
        self.identifiers()
        self.gap()
        param_at = self.param()
        self.threshold()
        self.item_nouns()
        ranked_at = self.ranking(param_at)
        self.language_flags()
        self.one(ranked_at)
        self.sums()
        self.pronouns_and_ids()
        self.universals(ranked_at)
        self.question_forms()
        self.dashes()
        self.not_fillers()
        self.which_ones()
        self.which_of_all()
        self.ellipsis()
        return self.finish()

    # ----------------------------------------------------- what a domain adds
    def item_words(self) -> list[str]:
        """The words that name items (with their plurals), for "the worst unit" and "top 3 units"."""
        return []

    def ranking_blockers(self) -> list[str]:
        """Words that make a ranking word about something other than items ("highest floor")."""
        return []

    # ------------------------------------------------------------------ steps
    def hit(self, kind: str, said: str, means: str, slot: str = "") -> None:
        p = self.p
        p.hits.append({"kind": kind, "said": said, "means": means})
        if slot:
            p.said[slot] = (p.said[slot] + ", " if slot in p.said else "") + said

    def identifiers(self) -> None:
        """Identifiers, by the patterns the pack gives."""
        p, norm, cover = self.p, self.norm, self.cover
        for spec in self.meta.get("identifiers", []):
            for match in rx(spec["pattern"]).finditer(norm):
                value = re.sub(r"\s+", "", match.group(0)).upper()
                cover.take(match)
                if (spec["field"], value) not in p.ids:
                    p.ids.append((spec["field"], value))
                    self.hit("identifier", match.group(0), f"{spec['field']} {value}", "ids")
                self.id_spans.append((*match.span(), spec["field"]))
        for (_, left, kind), (right, _, other) in zip(sorted(self.id_spans), sorted(self.id_spans)[1:]):
            between = norm[left:right].strip()
            if between in self.langs.words("range_words"):
                # "50031 to 50033": a range of identifiers is not the two at its ends. Not read, so not answered.
                self.extra_unknown.append(between)
            elif kind != other and between and not has_word(between, self.lists):
                p.flags.add("same")     # "HRU409 tagged 50026" says both are one item; the handler checks that
        if p.ids:       # the field's own name next to an identifier ("maximo id 50031") says nothing more
            for word in self.meta.get("id_words", []):
                cover.take(*mentions_all(norm, word))

    def gap(self) -> None:
        """A known gap of this site: what its data cannot answer."""
        if (gap := self.sem.find_gap(self.norm)):
            self.p.gap = gap
            self.cover.take(gap["match"])
            self.hit("known gap", gap["word"], gap.get("id", "gap"))

    def param(self, skip: tuple = ()) -> tuple[int, int] | None:
        """A parameter of the glossary; returns where it stands. ``skip``: names a term step already used."""
        if (found := self.sem.lookup("parameters", self.norm, skip=skip)):
            self.p.param = found[0]
            self.cover.take(*found[1])
            self.hit("parameter", found[1][0].group(0), found[0], "param")
            return found[1][0].span()
        return None

    def negated_term(self, section: str, kind: str, slot: str) -> tuple[str, bool] | None:
        """A term of ``section`` that a negation may turn around ("not operating"): (term, negated).

        Mentions with and without a negation in one question are two conditions one filter cannot hold:
        the second is reported. So is a plan ("to be retired"): the data holds what is, not what will be.
        """
        norm, langs = self.norm, self.langs
        found = self.sem.lookup(section, norm)
        if not found:
            return None
        first = min(found[1], key=lambda m: m.start())
        negation = langs.negation_before(norm[: first.start()], norm)
        for match in found[1]:
            before = langs.negation_before(norm[: match.start()], norm)
            if (before is None) != (negation is None):
                # "not operating on L4 and operating on L5": two conditions, and one filter cannot hold both.
                self.extra_unknown.append(norm[before[0] if before else match.start():match.end()])
            self.cover.take(match)
            if before:
                self.cover.span(before[0], match.start())   # the negation and what joins it to the word ("non-")
            for pattern in langs.phrases("future_patterns"):
                # "which units are to be retired": a plan. The data holds what is, not what will be.
                until = before[0] if before else match.start()
                self.extra_unknown += [m.group(0) for m in rx(pattern).finditer(norm[:until].rstrip())]
        self.hit(kind, first.group(0), ("not " if negation else "") + found[0], slot)
        return found[0], negation is not None

    def threshold(self) -> None:
        """One numeric condition: "under 3 years", "health above 80", "built before 2015"."""
        p, norm, sem, langs = self.p, self.norm, self.sem, self.langs
        units = sem.unit_words()
        latin = alternation([u for u in units if not CJK.search(u)])
        cjk = alternation([u for u in units if CJK.search(u)])
        unit = "(?:" + "|".join(x for x in (f"(?:{latin})(?![a-z0-9])" if latin else "", cjk) if x) + ")" if units else None
        unit_part = rf"(?:\s*({unit}))?" if unit else "()"
        found: list[tuple[re.Match, str]] = []
        for lang in langs.all:
            for op, words in (lang.data.get("compare_before") or {}).items():
                if words:
                    found += [(m, op) for m in
                              rx(rf"(?<![a-z0-9=<>])(?:{alternation(words)})(?![=<>])\s*({NUMBER}){unit_part}").finditer(norm)]
            for op, words in (lang.data.get("compare_after") or {}).items():
                if words:
                    found += [(m, op) for m in
                              rx(rf"(?<![a-z0-9.])({NUMBER}){unit_part}\s*(?:{alternation(words)})").finditer(norm)]
        found = [f for f in found if not self.cover.taken(*f[0].span(1))]
        if not found:
            return
        match, op = max(found, key=lambda f: f[0].end() - f[0].start())
        number, unit_word = float(match.group(1)), match.group(2) or ""
        number = int(number) if number == int(number) else number
        named = p.param if sem.numeric(p.param) else None
        by_unit = units.get(unit_word, [])
        if named and unit_word and named not in by_unit:
            target = None           # "installed more than 10 years": the unit does not measure that parameter
        else:
            target = named or (by_unit[0] if by_unit else None)
        if not target or not sem.plausible(target, number):
            return                  # nothing sensible to compare: left unexplained on purpose
        p.threshold = (target, op, number)
        self.cover.take(match)
        self.hit("threshold", match.group(0), f"{target} {op} {number}", "threshold")

    def item_nouns(self) -> None:
        """Where the question names items, by an item word (``item_words``): the nouns "one" and a ranking
        are read against, and what tells "list pallets, the ones over 10" from "the ones over 10"."""
        spans = sorted({m.span() for word in self.item_words() for m in mentions_all(self.norm, word)})
        self.nouns = sorted(set(self.nouns) | set(spans))
        self.named += [span for span in spans if span not in self.named]

    def ranking(self, param_at: tuple[int, int] | None) -> int:
        """ "worst", "oldest", "top 3": the pack says which field each ranking word sorts by.

        Returns where the ranking word stands."""
        p, norm, sem, langs, cover = self.p, self.norm, self.sem, self.langs, self.cover
        at = 0
        blockers = [normalize(w) for w in self.ranking_blockers()]
        for entry in sem.vocab.get("rankings") or []:
            for word in entry.get("words", []):
                for match in mentions_all(norm, word):
                    after = norm[match.end():].lstrip()
                    if any(after == w or after.startswith(w + " ") or (CJK.search(w) and after.startswith(w))
                           for w in blockers):
                        continue   # "highest floor" is about floors, not about a ranking of items
                    default = sem.vocab.get("default_rank_field")
                    by_param = sem.numeric(p.param) and _ranks_by(norm, param_at, match, self.nouns, langs)
                    sort_field = entry.get("field") or (p.param if by_param else default)
                    if not sort_field:
                        continue
                    sort = (sort_field, entry.get("direction", "asc"))
                    if p.sort and p.sort != sort:
                        self.extra_unknown.append(match.group(0))    # "2 best and 2 worst": one ranking per question
                    cover.take(match)
                    if p.sort:
                        continue
                    p.sort, at = sort, match.start()
                    self.hit("ranking", match.group(0), f"{sort_field} {p.sort[1]}", "ranking")
        if not p.sort:
            return at
        words = [w for w in self.item_words() if not CJK.search(w)]
        words += [w for e in sem.vocab.get("rankings") or [] for w in e.get("words", []) if not CJK.search(w)]
        for pattern in langs.phrases("limit_patterns"):
            if "{words}" in pattern and not words:
                continue
            for match in rx(r"(?<![a-z0-9])" + pattern.replace("{words}", alternation(words))).finditer(norm):
                if cover.taken(*match.span(1)) or int(match.group(1)) == 0:
                    continue                # "worst 0 units" asks for nothing a ranking can give: left unexplained
                if p.limit is None:
                    p.limit = int(match.group(1))
                    self.hit("limit", match.group(0), str(p.limit))
                elif p.limit != int(match.group(1)):
                    continue                # a second, different limit: left unexplained, so it is reported
                cover.take(match)
        return at

    def language_flags(self) -> None:
        """The language's question words and pronouns. The longest phrase wins where two overlap ("them"
        beats "the", "which room" beats "which")."""
        p, norm = self.p, self.norm
        spans: list[tuple[int, int, str]] = []
        for lang in self.langs.all:
            for flag, phrases in lang.flags.items():
                for phrase in phrases:
                    spans += [(m.start(), m.end(), flag) for m in mentions_all(norm, phrase)]
            for pattern in lang.data.get("there_patterns", []):
                spans += [(m.start(), m.end(), "there") for m in rx(pattern).finditer(norm)]
            if norm in {normalize(w) for w in lang.data.get("help_exact", [])}:
                spans.append((0, len(norm), "help"))
        for start, end, flag in sorted(spans, key=lambda s: (s[0] - s[1], s[0])):
            if all(end <= k[0] or start >= k[1] or (start, end) == (k[0], k[1]) for k in self.kept):
                self.kept.append((start, end, flag))
                p.flags.add(flag)
                self.cover.span(start, end)
                if flag in ("one", "set"):
                    p.said.setdefault(flag, norm[start:end])
                    self.pronouns.append((start, end, flag))
                if flag == "there":
                    p.said.setdefault(flag, norm[start:end])

    def one(self, ranked_at: int) -> None:
        """ "the worst unit", "which HRU is the oldest", "which one of them is best" ask for one."""
        p, norm, langs = self.p, self.norm, self.langs
        listed = {normalize(w) for w in self.item_words()}
        # The longest name counts: "heat recovery unit", not the "heat recovery" inside it.
        named = [n for n in self.nouns if not any(o != n and o[0] <= n[0] and n[1] <= o[1] for o in self.nouns)]
        said = [norm[start:end] for start, end in named]
        # A word is singular when the pack also lists it with an "s".
        single = said[0] if said and all(word + "s" in listed for word in said) else ""
        for pattern in langs.phrases("one_patterns"):
            for match in rx(pattern).finditer(norm):
                if any(start <= match.start() < end for start, end, _ in self.pronouns):
                    continue                                    # "this one" is a pronoun, not a number
                single = single or match.group(0)
                if not p.sort and not p.ids and any(match.end() <= start and not norm[match.end():start].strip()
                                                    for start, _ in named):
                    self.extra_unknown.append(match.group(0))   # "one unit in room 401": which one? Not read.
        if not p.sort and not p.ids:
            self.extra_unknown += [m.group(0) for pattern in langs.phrases("one_refused_patterns")
                                   for m in rx(pattern).finditer(norm)          # "show one of them"
                                   if not any(start <= m.start() < end for start, end, _ in self.pronouns)]
        if p.sort and any(rx(pattern).search(norm[:ranked_at]) for pattern in langs.phrases("singular_verb_patterns")):
            single = single or norm[ranked_at:].split()[0]                 # "which of the units has the lowest ..."
        if p.sort and p.limit is None and single:
            p.limit = 1
            self.hit("limit", single, "1 (asked for one)")

    def sums(self) -> None:
        """ "the total remaining life of 50024 and 50025": the values can be listed, not added up."""
        p, norm, sem = self.p, self.norm, self.sem
        if len(p.ids) != 1 and "one" not in p.flags:
            values = [m.start() for name in sem.vocab.get("parameters") or {} if sem.numeric(name)
                      for m in sem.mentions_of("parameters", name, norm)]
            for match in [m for word in self.langs.phrases("sum_words") for m in mentions_all(norm, word)]:
                if "param" in p.slots() or any(match.end() <= at and not any(match.end() <= start < at
                                                                             for start, _ in self.nouns)
                                               for at in values):
                    self.extra_unknown.append(match.group(0))

    def pronouns_and_ids(self) -> None:
        """ "this unit and HRU409": two items, and one of them is not named."""
        norm = self.norm
        for start, end, _ in self.pronouns:
            owns = any(norm[start:].startswith(word) for word in self.langs.words("possessives"))   # "50031 and its status"
            for left, right, _ in self.id_spans:
                if end < left and has_word(norm[end:left], self.lists) \
                        or right < start and has_word(norm[right:start], self.lists) and not owns:
                    self.extra_unknown.append(norm[start:end])

    def universals(self, ranked_at: int) -> None:
        """ "all assets and their status": the question itself names the items, with "all". A pronoun after
        them points at those, not at the last answer; read as a reference, the earlier list would be
        answered for. "the units, what is their status" has no "all" and still refers back."""
        p, norm, langs, pronouns = self.p, self.norm, self.langs, self.pronouns
        everything = self.everything = [m.end() for word in langs.phrases("universals") for m in mentions_all(norm, word)]

        def named_here(at: int) -> bool:
            return any(said_all <= start and stop <= at and not any(said_all <= other[0] < start for other in pronouns)
                       for said_all in everything for start, stop in self.named)

        if p.sort and p.limit is None and ends_with(norm[:ranked_at], langs.words("rank_by")) \
                and any(said_all < ranked_at for said_all in everything):
            p.flags.add("every")        # "all units by lowest health": the whole list in that order, not the top 5
        here = [pronoun for pronoun in pronouns if named_here(pronoun[0])]
        for start, end, flag in here:
            self.hit("pronoun", norm[start:end], self.items_here)
            if all(other in here for other in pronouns if other[2] == flag):
                p.flags.discard(flag)
                p.said.pop(flag, None)

    def question_forms(self) -> None:
        for start, end in self.langs.question_spans(self.norm):
            self.cover.span(start, end)          # "running-not-running": a question form, already read as one

    def dashes(self) -> None:
        norm = self.norm
        for index, char in enumerate(norm):
            # A dash with a space on each side is punctuation ("L4 - the operating ones"). Any other dash
            # that no rule used ("50031-50033", "-operating") stays visible and is reported.
            if char == "-" and norm[index - 1:index] in ("", " ") and norm[index + 1:index + 2] in ("", " ") \
                    and not self.cover.taken(index, index + 1):
                self.cover.span(index, index + 1)

    def not_fillers(self) -> None:
        # A word written only with filler characters ("upstairs" in Chinese) is still a word. The locale says
        # where it stands as one; glued to a place or a site word before it, it is two fillers.
        for pattern in self.langs.phrases("not_filler_patterns"):
            self.extra_unknown += [m.group(0) for m in rx(pattern).finditer(self.norm) if not self.cover.taken(*m.span())]

    def which_ones(self) -> None:
        for pattern in self.langs.phrases("which_ones_patterns"):
            if (match := rx(pattern).search(self.norm)):
                self.p.said.setdefault("which_ones", match.group(0))

    def which_of_all(self) -> None:
        """ "which ones of all pallets": "all" names the items, so "which ones" does not point at the last
        answer. After ``universals`` and ``which_ones``."""
        if self.everything:
            self.p.said.pop("which_ones", None)

    def ellipsis(self) -> None:
        if not self.named and not self.everything:
            # "the operating ones", with no item named: after a list, that means the ones in the list (``decide``).
            for pattern in self.langs.phrases("ellipsis_patterns"):
                if (match := rx(pattern).search(self.norm)):
                    self.p.flags.add("ellipsis")
                    self.p.said.setdefault("ellipsis", match.group(0))
                    break

    def finish(self) -> Parsed:
        extra = frozenset(normalize(w) for w in self.sem.vocab.get("filler_words") or [])
        self.p.unknown = list(dict.fromkeys(self.langs.unknown_words(self.cover.rest(), extra) + self.extra_unknown))
        return self.p


def parse(norm: str, pack) -> Parsed:
    """The question as the pack's domain reads it."""
    return pack.domain.reader(norm, pack).read()


def decide(p: Parsed, session: dict[str, Any], domain) -> tuple[str, str]:
    """Pick one intent, then refuse it if the question holds more than it would answer.

    Returns (intent, reason). The domain resolves what "them", "the ... ones" and "there" point at
    (``refer_back``) and picks the handler (``pick``), by an order it documents; the checks are the core's.
    """
    ones, which, there = (p.said.pop(word, "") for word in ("ellipsis", "which_ones", "there"))
    domain.refer_back(p, session, ones, which, there)
    intent, reason = _pick(p, session, domain)
    pronouns = [slot for slot in ("one", "set") if slot in p.flags]
    no_referent = pronouns and session.get(domain.referent) is None and not p.ids
    if intent == "fallback" and not p.unknown and p.said:
        # No handler takes this combination. Say which words were understood, so the refusal names
        # what stopped it instead of a bare "can't answer".
        if no_referent:
            p.blocked, p.unused = "referent", [p.said.get(slot, slot) for slot in pronouns]
            return "fallback", f"'{p.unused[0]}' has no earlier answer to refer to"
        p.blocked, p.unused = "unused", list(dict.fromkeys(p.said.values()))
        return "fallback", "the words were understood, but no handler answers this combination of them"
    if intent in NEVER_BLOCKED:
        return intent, reason
    if p.unknown:
        p.blocked, p.partial = "unknown", intent
        return "fallback", (f"{intent} matched ({reason}), but these words were not understood: "
                            f"{', '.join(p.unknown)}. Not answering a wider question.")
    if no_referent:
        p.blocked, p.partial, p.unused = "referent", intent, [p.said.get(slot, slot) for slot in pronouns]
        return "fallback", f"'{p.unused[0]}' has no earlier answer to refer to"
    ignored = sorted(p.slots() - domain.uses.get(intent, set()))
    if ignored:
        p.blocked, p.partial, p.unused = "unused", intent, [p.said.get(slot, slot) for slot in ignored]
        return "fallback", (f"{intent} matched ({reason}), but it would ignore: {', '.join(p.unused)}. "
                            "Not answering as if that were absent.")
    return intent, reason


def _pick(p: Parsed, session: dict[str, Any], domain) -> tuple[str, str]:
    if "help" in p.flags:
        return "help", "asked what the agent can do"
    if p.gap:       # also next to an identifier: "temperature of 50031" is about the gap, not a lookup of 50031
        return "known_gap", f"'{p.gap['word']}' is a known gap of this facility"
    return domain.pick(p, session)


def option_reply(norm: str, options: list[str], all_words: list[str]) -> str | None:
    """A reply that IS one option: "all", an option's name, or whole words of exactly one of them.

    Nothing looser: a longer message that merely mentions an option is a new
    question, and a bare number is not a position in the list.
    """
    if norm in {normalize(w) for w in all_words}:
        return "*"
    exact = [o for o in options if normalize(o) == norm]
    if exact:
        return exact[0]
    whole_words = rx(r"(?<![a-z0-9])" + re.escape(norm) + r"(?![a-z0-9])")      # "block 37", never "lock 37"
    partial = [o for o in options if len(norm) >= 3 and whole_words.search(normalize(o))]
    return partial[0] if len(partial) == 1 else None
