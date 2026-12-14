"""Deterministic router: question -> entities -> intent.

No model is involved. Three kinds of words are read, each from its own place:

- language words (question words, pronouns, negations, comparisons): ``locale/``
- facility words (classes, parameters, values, levels): the pack's vocabulary
- phrasings learned through Eval: the pack's routes (see ``learned.py``)

Two checks stand between a question and an answer, and both refuse rather than
guess:

1. Every word a rule uses is marked as explained (``Cover``). Content left
   over is ``Parsed.unknown``: "which units were recalled" is not answered
   with the whole inventory.
2. Everything that was understood must also be USED by the handler that would
   answer (``USES``). "is 50031 on L2" understands the level, but looking up
   50031 would ignore it, so it is not answered as a lookup.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from ..text import CJK, Cover, mentions_all, normalize, rx

DEFAULT_ROOM_NUMBER = r"[a-z]{0,2}\d{1,4}[a-z]?"
NEVER_BLOCKED = ("fallback", "help", "known_gap")

# What each handler does something with. Anything else a question carries stops that handler.
USES = {
    "asset_lookup": {"ids", "one", "klass"},
    "asset_param": {"ids", "one", "klass", "param"},
    "asset_location": {"ids", "one", "klass", "rooms"},        # "which room is it in"
    "set_param": {"set", "klass", "param"},
    "asset_filter": {"set", "room", "level", "klass", "status", "threshold", "manufacturer", "ranking"},
    "room_contents": {"room", "klass"},
    "level_inventory": {"level", "klass"},
    "level_rooms": {"level", "rooms"},
    "facility_inventory": {"klass"},
    "clarify_level": {"klass"},
}


@dataclass
class Parsed:
    norm: str
    ids: list[tuple[str, str]] = field(default_factory=list)   # (field, value)
    klass: str | None = None
    param: str | None = None
    status: tuple[str, bool] | None = None      # (value, negated)
    manufacturer: str | None = None
    levels: list[str] = field(default_factory=list)
    level_group: dict | None = None
    level_unknown: str | None = None
    room_ref: str | None = None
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

    @property
    def has_filter(self) -> bool:
        return bool(self.status or self.threshold or self.sort or self.manufacturer)

    @property
    def has_level(self) -> bool:
        return bool(self.levels or self.level_group or self.level_unknown)

    def slots(self) -> set[str]:
        """What the question carries that an answer must do something with."""
        out = {name for name, present in (
            ("ids", self.ids), ("one", "one" in self.flags), ("set", "set" in self.flags), ("room", self.room_ref),
            # A question about rooms as such ("which rooms have assets"), not about one room by its number.
            ("rooms", "room_word" in self.flags and not self.room_ref),
            ("level", self.has_level), ("klass", self.klass), ("status", self.status), ("threshold", self.threshold),
            ("manufacturer", self.manufacturer), ("ranking", self.sort)) if present}
        # A parameter is used up when it is what a condition or a ranking is about.
        if self.param and self.param not in ((self.threshold or [None])[0], (self.sort or [None])[0]):
            out.add("param")
        return out


def _alternation(words: list[str]) -> str:
    return _joined(tuple(words))


@lru_cache(maxsize=None)
def _joined(words: tuple[str, ...]) -> str:
    return "|".join(re.escape(normalize(w)) for w in sorted(words, key=len, reverse=True) if normalize(w))


def parse(norm: str, pack) -> Parsed:
    sem, langs, meta = pack.semantic, pack.languages, pack.meta
    fields = meta.get("fields") or {}
    p = Parsed(norm=norm)
    cover = Cover(norm)
    extra_unknown: list[str] = []
    id_spans: list[tuple[int, int]] = []
    room_span: tuple[int, int] | None = None
    named_assets: list[tuple[int, int]] = []     # where the question names assets: a class or an asset word
    pronouns: list[tuple[int, int, str]] = []

    def hit(kind: str, said: str, means: str, slot: str = "") -> None:
        p.hits.append({"kind": kind, "said": said, "means": means})
        if slot:
            p.said[slot] = (p.said[slot] + ", " if slot in p.said else "") + said

    # identifiers (patterns come from the pack)
    for spec in meta.get("identifiers", []):
        for match in rx(spec["pattern"]).finditer(norm):
            value = re.sub(r"\s+", "", match.group(0)).upper()
            cover.take(match)
            if (spec["field"], value) not in p.ids:
                p.ids.append((spec["field"], value))
                hit("identifier", match.group(0), f"{spec['field']} {value}", "ids")
            id_spans.append(match.span())
    for (_, left), (right, _) in zip(sorted(id_spans), sorted(id_spans)[1:]):
        if norm[left:right].strip() in langs.words("range_words"):
            # "50031 to 50033": a range of identifiers is not the two at its ends. Not read, so not answered.
            extra_unknown.append(norm[left:right].strip())
    if p.ids:       # the field's own name next to an identifier ("maximo id 50031") says nothing more
        for word in meta.get("id_words", []):
            cover.take(*mentions_all(norm, word))

    _levels(p, cover, norm, pack, hit, extra_unknown)

    # one room, by number
    number = meta.get("room_number_pattern") or DEFAULT_ROOM_NUMBER
    for pattern in langs.phrases("room_patterns"):
        match = rx(r"(?<![a-z0-9])" + pattern.replace("{n}", number)).search(norm)
        if match and not cover.taken(*match.span(1)):
            p.room_ref = match.group(1).upper()
            room_span = match.span()
            cover.take(match)
            hit("room", match.group(0), f"room number {p.room_ref}", "room")
            break

    # facility vocabulary
    if (gap := sem.find_gap(norm)):
        p.gap = gap
        cover.take(gap["match"])
        hit("known gap", gap["word"], gap.get("id", "gap"))
    if (found := sem.lookup("asset_classes", norm)):
        p.klass = found[0]
        cover.take(*found[1])
        named_assets += [m.span() for m in found[1]]
        hit("asset class", found[1][0].group(0), sem.label("asset_classes", found[0]), "klass")
    if (found := sem.lookup("status_values", norm)):
        first = min(found[1], key=lambda m: m.start())
        negation = langs.negation_before(norm[: first.start()], norm)
        p.status = (found[0], negation is not None)
        cover.take(*found[1])
        if negation:
            cover.span(negation[0], first.start())      # the negation and what joins it to the word ("non-")
        hit("status", first.group(0), ("not " if negation else "") + found[0], "status")
    if (found := sem.lookup("manufacturers", norm)):
        p.manufacturer = found[0]
        cover.take(*found[1])
        hit("manufacturer", found[1][0].group(0), found[0], "manufacturer")
    # "status" next to a status value, "made by" next to a maker: the field's own name, not a second question.
    named = tuple(fields[key] for key, value in (("status", p.status), ("maker", p.manufacturer))
                  if value and fields.get(key))
    for name in named:
        cover.take(*sem.mentions_of("parameters", name, norm))
    if (found := sem.lookup("parameters", norm, skip=named)):
        p.param = found[0]
        cover.take(*found[1])
        hit("parameter", found[1][0].group(0), found[0], "param")

    _threshold(p, cover, norm, pack, hit)
    _ranking(p, cover, norm, pack, hit)

    # language words: longest phrase wins where two overlap ("them" beats "the", "which room" beats "which")
    spans: list[tuple[int, int, str]] = []
    for lang in langs.all:
        for flag, phrases in lang.flags.items():
            for phrase in phrases:
                spans += [(m.start(), m.end(), flag) for m in mentions_all(norm, phrase)]
        if norm in {normalize(w) for w in lang.data.get("help_exact", [])}:
            spans.append((0, len(norm), "help"))
    kept: list[tuple[int, int, str]] = []
    for start, end, flag in sorted(spans, key=lambda s: (s[0] - s[1], s[0])):
        if all(end <= k[0] or start >= k[1] or (start, end) == (k[0], k[1]) for k in kept):
            kept.append((start, end, flag))
            p.flags.add(flag)
            cover.span(start, end)
            if flag in ("one", "set"):
                p.said.setdefault(flag, norm[start:end])
                pronouns.append((start, end, flag))
    for section, flag in (("asset_words", "asset_word"), ("room_words", "room_word")):
        found_words = sem.words(section, norm)
        if flag == "asset_word" and room_span:
            # "unit 401": the word in front of a room number names the room, not an asset.
            found_words = [m for m in found_words if not room_span[0] <= m.start() < room_span[1]]
        if found_words:
            p.flags.add(flag)
            cover.take(*found_words)
            if flag == "asset_word":
                named_assets += [m.span() for m in found_words]
            if flag == "room_word":
                p.said.setdefault("rooms", found_words[0].group(0))
            listed = {normalize(w) for w in sem.vocab.get(section) or []}
            if flag == "asset_word" and p.sort and p.limit is None \
                    and all(m.group(0) + "s" in listed for m in found_words):
                # "the worst unit" asks for one. A word is singular when the pack also lists it with an "s".
                p.limit = 1
                hit("limit", found_words[0].group(0), "1 (asked for one)")
    # "all assets and their status": the question itself names the assets, with "all". A pronoun after
    # them points at those, not at the last answer; read as a reference, the earlier list would be
    # answered for. "the units, what is their status" has no "all" and still refers back.
    everything = [m.end() for word in langs.phrases("universals") for m in mentions_all(norm, word)]

    def named_here(at: int) -> bool:
        return any(said_all <= start and stop <= at and not any(said_all <= other[0] < start for other in pronouns)
                   for said_all in everything for start, stop in named_assets)

    here = [pronoun for pronoun in pronouns if named_here(pronoun[0])]
    for start, end, flag in here:
        hit("pronoun", norm[start:end], "the assets named in this question")
        if all(other in here for other in pronouns if other[2] == flag):
            p.flags.discard(flag)
            p.said.pop(flag, None)
    for start, end in langs.question_spans(norm):
        cover.span(start, end)          # "running-not-running": a question form, already read as one
    about_levels = any(mentions_all(norm, word) for lang in langs.all for word in lang.flags.get("level_word", []))
    if p.sort and about_levels and not p.has_level and not p.ids and not (p.klass or "asset_word" in p.flags):
        # "which level is highest": a ranking of levels, not of assets. Nothing here can answer it.
        extra_unknown.append(p.said.pop("ranking", "ranking"))
        p.sort = p.limit = None
    for index, char in enumerate(norm):
        # A dash with a space on each side is punctuation ("L4 - the operating ones"). Any other dash
        # that no rule used ("50031-50033", "-operating") stays visible and is reported.
        if char == "-" and norm[index - 1:index] in ("", " ") and norm[index + 1:index + 2] in ("", " ") \
                and not cover.taken(index, index + 1):
            cover.span(index, index + 1)

    # A word written only with filler characters ("upstairs" in Chinese) is still a word. The locale says
    # where it stands as one; glued to a level or a building word before it, it is two fillers.
    for pattern in langs.phrases("not_filler_patterns"):
        extra_unknown += [m.group(0) for m in rx(pattern).finditer(norm) if not cover.taken(*m.span())]

    extra = frozenset(normalize(w) for w in sem.vocab.get("filler_words") or [])
    p.unknown = list(dict.fromkeys(langs.unknown_words(cover.rest(), extra) + extra_unknown))
    return p


def _levels(p: Parsed, cover: Cover, norm: str, pack, hit, extra_unknown: list[str]) -> None:
    """Levels: several may be named, a range is filled in, one group / one unknown level per question."""
    sem, langs = pack.semantic, pack.languages
    ranges, lists = langs.words("range_words"), langs.words("list_words")
    order = {name: index for index, name in enumerate(sem.level_names)}
    previous: dict | None = None
    for item in sem.find_levels(norm, langs):
        if cover.taken(*item["span"]):
            continue
        between = norm[previous["span"][1]:item["span"][0]].strip() if previous else None
        if item["kind"] == "name":
            if item["name"] not in p.levels:
                p.levels.append(item["name"])
            hit("level", item["said"], item["name"], "level")
        elif item["kind"] == "group":
            if p.level_group:
                previous = None
                continue
            p.level_group = {"group": item["group"], "members": item["members"], "alias": item["said"]}
            hit("level group", item["said"], f"{item['group']} = {', '.join(item['members'])}", "level")
        else:
            if p.level_unknown:
                previous = None
                continue
            p.level_unknown = item["label"]
            hit("level", item["said"], f"{item['label']} (not in this facility)", "level")
        cover.span(*item["span"])
        groups = [set(entry.get("members", [])) for entry in (sem.vocab.get("level_groups") or {}).values()]
        if between in ranges:
            if previous["kind"] == "name" and item["kind"] == "name" \
                    and not any({previous["name"], item["name"]} <= group for group in groups):
                low, high = sorted((order[previous["name"]], order[item["name"]]))
                p.levels += [name for name in sem.level_names[low:high + 1] if name not in p.levels]
                p.levels.sort(key=order.__getitem__)    # a range reads bottom to top
                cover.span(previous["span"][1], item["span"][0])
                hit("level range", f'{previous["said"]} {between} {item["said"]}',
                    ", ".join(sem.level_names[low:high + 1]), "level")
            elif {previous["kind"], item["kind"]} == {"group", "name"} and any(
                    previous.get("name", item.get("name")) in group for group in groups):
                cover.span(previous["span"][1], item["span"][0])     # "L1-Block 37": the group, then its part
            else:
                # A range whose ends are not both single levels, or are two parts of one level
                # ("block 35 to block 37": there is no order between them): say so.
                extra_unknown.append(between)
        elif between in lists:
            cover.span(previous["span"][1], item["span"][0])
        previous = item
    if p.level_group and set(p.level_group["members"]) & set(p.levels):
        p.level_group = None   # "L1 block 37": the block already says which one


def _threshold(p: Parsed, cover: Cover, norm: str, pack, hit) -> None:
    """One numeric condition: "under 3 years", "health above 80", "built before 2015"."""
    sem, langs = pack.semantic, pack.languages
    units = sem.unit_words()
    latin = _alternation([u for u in units if not CJK.search(u)])
    cjk = _alternation([u for u in units if CJK.search(u)])
    unit = "(?:" + "|".join(x for x in (f"(?:{latin})(?![a-z0-9])" if latin else "", cjk) if x) + ")" if units else None
    unit_part = rf"(?:\s*({unit}))?" if unit else "()"
    found: list[tuple[re.Match, str]] = []
    for lang in langs.all:
        for op, words in (lang.data.get("compare_before") or {}).items():
            if words:
                found += [(m, op) for m in
                          rx(rf"(?<![a-z0-9=<>])(?:{_alternation(words)})(?![=<>])\s*(\d+){unit_part}").finditer(norm)]
        for op, words in (lang.data.get("compare_after") or {}).items():
            if words:
                found += [(m, op) for m in
                          rx(rf"(?<![a-z0-9])(\d+){unit_part}\s*(?:{_alternation(words)})").finditer(norm)]
    found = [f for f in found if not cover.taken(*f[0].span(1))]
    if not found:
        return
    match, op = max(found, key=lambda f: f[0].end() - f[0].start())
    number, unit_word = int(match.group(1)), match.group(2) or ""
    named = p.param if sem.numeric(p.param) else None
    by_unit = units.get(unit_word, [])
    if named and unit_word and named not in by_unit:
        target = None           # "installed more than 10 years": the unit does not measure that parameter
    else:
        target = named or (by_unit[0] if by_unit else None)
    if not target or not sem.plausible(target, number):
        return                  # nothing sensible to compare: left unexplained on purpose
    p.threshold = (target, op, number)
    cover.take(match)
    hit("threshold", match.group(0), f"{target} {op} {number}", "threshold")


def _ranking(p: Parsed, cover: Cover, norm: str, pack, hit) -> None:
    """ "worst", "oldest", "top 3": the pack says which field each ranking word sorts by."""
    sem, langs = pack.semantic, pack.languages
    level_words = [normalize(w) for w in langs.phrases("level_suffixes")]
    level_words += [normalize(w) for lang in langs.all for w in lang.flags.get("level_word", [])]
    for entry in sem.vocab.get("rankings") or []:
        for word in entry.get("words", []):
            for match in mentions_all(norm, word):
                after = norm[match.end():].lstrip()
                if any(after == w or after.startswith(w + " ") or (CJK.search(w) and after.startswith(w))
                       for w in level_words):
                    continue   # "highest floor" is about floors, not about a ranking of assets
                default = sem.vocab.get("default_rank_field")
                sort_field = entry.get("field") or (p.param if sem.numeric(p.param) else default)
                if not sort_field or p.sort:
                    continue
                p.sort = (sort_field, entry.get("direction", "asc"))
                cover.take(match)
                hit("ranking", match.group(0), f"{sort_field} {p.sort[1]}", "ranking")
    if not p.sort:
        return
    words = [w for w in sem.vocab.get("asset_words") or [] if not CJK.search(w)]
    words += [a for e in (sem.vocab.get("asset_classes") or {}).values() for a in e.get("aliases", []) if not CJK.search(a)]
    words += [w for e in sem.vocab.get("rankings") or [] for w in e.get("words", []) if not CJK.search(w)]
    for pattern in langs.phrases("limit_patterns"):
        if "{words}" in pattern and not words:
            continue
        for match in rx(r"(?<![a-z0-9])" + pattern.replace("{words}", _alternation(words))).finditer(norm):
            if cover.taken(*match.span(1)) or int(match.group(1)) == 0:
                continue                # "worst 0 units" asks for nothing a ranking can give: left unexplained
            if p.limit is None:
                p.limit = int(match.group(1))
                hit("limit", match.group(0), str(p.limit))
            elif p.limit != int(match.group(1)):
                continue                # a second, different limit: left unexplained, so it is reported
            cover.take(match)


def decide(p: Parsed, session: dict[str, Any]) -> tuple[str, str]:
    """Pick one intent, then refuse it if the question holds more than it would answer.

    Returns (intent, reason). The order of the rules matters and is documented.
    """
    intent, reason = _pick(p, session)
    pronouns = [slot for slot in ("one", "set") if slot in p.flags]
    no_referent = pronouns and session.get("last_assets") is None and not p.ids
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
    ignored = sorted(p.slots() - USES.get(intent, set()))
    if ignored:
        p.blocked, p.partial, p.unused = "unused", intent, [p.said.get(slot, slot) for slot in ignored]
        return "fallback", (f"{intent} matched ({reason}), but it would ignore: {', '.join(p.unused)}. "
                            "Not answering as if that were absent.")
    return intent, reason


def _pick(p: Parsed, session: dict[str, Any]) -> tuple[str, str]:
    f = p.flags
    last = session.get("last_assets")
    has_last = last is not None          # an earlier answer listed assets (possibly none)
    assetish = bool(p.klass) or "asset_word" in f

    if "help" in f:
        return "help", "asked what the agent can do"
    if p.gap:       # also next to an identifier: "temperature of 50031" is about the gap, not a lookup of 50031
        return "known_gap", f"'{p.gap['word']}' is a known gap of this facility"
    if p.ids or ("one" in f and has_last and not p.room_ref and not p.has_level):
        why = "an asset identifier was given" if p.ids else "'it' refers to an asset from the last answer"
        if "where" in f:
            return "asset_location", why + " and the question asks where"
        if p.param and not (p.threshold or p.sort):
            return "asset_param", why + f" and asks for one value ({p.param})"
        return "asset_lookup", why
    about_rooms = "room_word" in f and not assetish and not p.has_filter and not p.room_ref
    scoped = p.has_level or bool(p.room_ref)
    if "set" in f and has_last and not about_rooms and "where" not in f \
            and (p.has_filter or p.param or "count" in f or "list" in f or assetish or scoped):
        if p.param and not p.has_filter and not scoped:
            return "set_param", f"'them' refers to the {len(last)} assets from the last answer"
        return "asset_filter", f"narrow the {len(last)} assets from the last answer"
    if p.room_ref:
        if p.has_filter:
            return "asset_filter", f"filter inside room {p.room_ref}"
        return "room_contents", f"room {p.room_ref} was named"
    if p.has_filter:
        return "asset_filter", "a status / threshold / ranking / manufacturer filter was given"
    if p.has_level:
        if "room_word" in f and not assetish:
            return "level_rooms", "a level was named and the question is about rooms"
        return "level_inventory", "a level was named"
    if assetish and ("count" in f or "list" in f):
        if "level_word" in f:
            return "clarify_level", "asks about a level without saying which"
        return "facility_inventory", "asks for the whole inventory"
    return "fallback", "no rule matched"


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
