"""How a question about a building is read: levels, rooms, asset classes, status, makers.

The core's ``Reader`` (``router/rules.py``) holds the steps every domain shares;
this one adds the words of a building and runs every step in its order. Then
``pick`` says which handler answers, by an order that is documented here and
that matters: the first rule that matches wins.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from agent_core.router.rules import Parsed, Reader, connects, has_word
from agent_core.text import CJK, mentions_all, rx

DEFAULT_ROOM_NUMBER = r"[a-z]{0,2}\d{1,4}[a-z]?"

# What each handler does something with. Anything else a question carries stops that handler.
USES = {
    "asset_lookup": {"ids", "one", "klass", "levels"},
    "asset_param": {"ids", "one", "klass", "param", "levels"},
    "asset_location": {"ids", "one", "klass", "rooms", "levels"},        # "which room is it in"
    "set_param": {"set", "klass", "param"},
    "asset_filter": {"set", "room", "level", "klass", "status", "threshold", "manufacturer", "ranking"},
    "room_contents": {"room", "klass"},
    "level_inventory": {"level", "klass"},
    "level_rooms": {"level", "rooms"},
    "facility_inventory": {"klass"},
    "clarify_level": {"klass", "levels"},
}
ONE_ASSET = ("asset_lookup", "asset_param", "asset_location")      # answers about named assets, not a list


@dataclass
class BuildingParsed(Parsed):
    klass: str | None = None
    status: tuple[str, bool] | None = None      # (value, negated)
    manufacturer: str | None = None
    levels: list[str] = field(default_factory=list)
    level_group: dict | None = None
    level_unknown: str | None = None
    room_ref: str | None = None

    SIGNATURE_FLAGS = Parsed.SIGNATURE_FLAGS | {"level_apart", "levels"}
    KEEP_WORDS = "level, number or name"

    @property
    def has_filter(self) -> bool:
        return bool(self.status or self.threshold or self.sort or self.manufacturer)

    @property
    def has_level(self) -> bool:
        return bool(self.levels or self.level_group or self.level_unknown)

    @property
    def negation_read(self) -> bool:
        return bool(self.status and self.status[1])

    def slots(self) -> set[str]:
        out = {name for name, present in (
            ("ids", self.ids), ("one", "one" in self.flags), ("set", "set" in self.flags), ("room", self.room_ref),
            # A question about rooms as such ("which rooms have assets"), not about one room by its number.
            ("rooms", "room_word" in self.flags and not self.room_ref),
            # A question about levels as such ("how many floors have ..."), not about one that is named.
            ("levels", "levels" in self.flags),
            ("level", self.has_level), ("klass", self.klass), ("status", self.status), ("threshold", self.threshold),
            ("manufacturer", self.manufacturer), ("ranking", self.sort)) if present}
        self._param_slot(out)
        return out

    def signature(self) -> tuple:
        group = self.level_group or {}
        return (tuple(self.ids), self.klass, self.param, self.status, self.manufacturer, tuple(self.levels),
                group.get("group"), tuple(group.get("members") or ()), self.level_unknown, self.room_ref,
                self.threshold, self.sort, self.limit, (self.gap or {}).get("id"),
                tuple(sorted(self.flags & self.SIGNATURE_FLAGS)))

    def dropped(self, theirs: "BuildingParsed") -> str:
        for name in ("klass", "param", "status", "manufacturer", "room_ref", "threshold", "sort", "limit", "level_unknown"):
            if getattr(self, name) is not None and getattr(self, name) != getattr(theirs, name):
                return f"it changes or drops what the question said ({name})"
        if (self.ids and set(self.ids) != set(theirs.ids)) or (self.levels and set(self.levels) != set(theirs.levels)):
            return "it changes which assets or levels the question named"
        if (self.level_group or {}).get("group") not in (None, (theirs.level_group or {}).get("group")):
            return "it drops the level the question named"
        if not (self.flags & {"set", "one"}) <= theirs.flags:
            return "it drops the reference to the earlier answer"
        if "levels" in self.slots() and not (theirs.has_level or "levels" in theirs.slots()):
            return "the question is about levels and it is not"
        return ""


class BuildingReader(Reader):
    parsed_class = BuildingParsed
    items_here = "the assets named in this question"

    def __init__(self, norm: str, pack):
        super().__init__(norm, pack)
        self.room_span: tuple[int, int] | None = None

    def read(self) -> BuildingParsed:
        self.identifiers()
        self.room_next_to_id()
        level_spans = self.levels()
        self.room(level_spans)
        self.gap()
        param_at = self.param(skip=self.terms())
        self.threshold()
        self.item_nouns()
        ranked_at = self.ranking(param_at)
        self.language_flags()
        self.word_flags()
        self.one(ranked_at)
        self.sums()
        self.pronouns_and_ids()
        self.universals(ranked_at)
        self.question_forms()
        self.levels_asked(level_spans)
        self.dashes()
        self.not_fillers()
        self.which_ones()
        self.ellipsis()
        return self.finish()

    def item_words(self) -> list[str]:
        sem = self.sem
        return list(sem.vocab.get("asset_words") or []) \
            + [a for e in (sem.vocab.get("asset_classes") or {}).values() for a in e.get("aliases", [])]

    def ranking_blockers(self) -> list[str]:
        """ "highest floor" is about floors, not about a ranking of assets."""
        langs = self.langs
        return langs.phrases("level_suffixes") + [w for lang in langs.all for w in lang.flags.get("level_word", [])]

    # ------------------------------------------------------------------ steps
    def room_next_to_id(self) -> None:
        """ "room 50031": an asset's number, not a room's."""
        norm = self.norm
        for word in self.sem.words("room_words", norm):
            for start, end, _ in self.id_spans:
                before = word.end() <= start and not norm[word.end():start].strip()
                after = word.start() == end and CJK.search(word.group(0))
                if (before or after) and not any(a <= word.start() and word.end() <= b for a, b in self.asks_where):
                    self.extra_unknown.append(norm[min(word.start(), start):max(word.end(), end)])

    def levels(self) -> list[tuple[int, int]]:
        """Levels: several may be named, a range is filled in, one group / one unknown level per question.

        Returns where they stand in the question."""
        p, norm, sem, langs, cover = self.p, self.norm, self.sem, self.langs, self.cover
        ranges, lists = langs.words("range_words"), self.lists
        order = {name: index for index, name in enumerate(sem.level_names)}
        previous: dict | None = None
        spans: list[tuple[int, int]] = []
        union = False           # "ground floor or block 35": the group as well as the part, not the part alone
        for item in sem.find_levels(norm, langs):
            if cover.taken(*item["span"]):
                continue
            spans.append(item["span"])
            between = norm[previous["span"][1]:item["span"][0]].strip() if previous else None
            if item["kind"] == "name":
                if item["name"] not in p.levels:
                    p.levels.append(item["name"])
                self.hit("level", item["said"], item["name"], "level")
            elif item["kind"] == "group":
                if p.level_group:
                    previous = None
                    continue
                p.level_group = {"group": item["group"], "members": item["members"], "alias": item["said"]}
                self.hit("level group", item["said"], f"{item['group']} = {', '.join(item['members'])}", "level")
            else:
                if p.level_unknown:
                    previous = None
                    continue
                p.level_unknown = item["label"]
                self.hit("level", item["said"], f"{item['label']} (not in this facility)", "level")
            cover.span(*item["span"])
            groups = [set(entry.get("members", [])) for entry in (sem.vocab.get("level_groups") or {}).values()]
            if between is not None and connects(between, ranges, langs):
                if previous["kind"] == "name" and item["kind"] == "name" \
                        and not any({previous["name"], item["name"]} <= group for group in groups):
                    low, high = sorted((order[previous["name"]], order[item["name"]]))
                    p.levels += [name for name in sem.level_names[low:high + 1] if name not in p.levels]
                    p.levels.sort(key=order.__getitem__)    # a range reads bottom to top
                    cover.span(previous["span"][1], item["span"][0])
                    self.hit("level range", f'{previous["said"]} {between} {item["said"]}',
                             ", ".join(sem.level_names[low:high + 1]), "level")
                elif {previous["kind"], item["kind"]} == {"group", "name"} and any(
                        previous.get("name", item.get("name")) in group for group in groups):
                    cover.span(previous["span"][1], item["span"][0])     # "L1-Block 37": the group, then its part
                else:
                    # A range whose ends are not both single levels, or are two parts of one level
                    # ("block 35 to block 37": there is no order between them): say so.
                    self.extra_unknown.append(between)
            elif between is not None and connects(between, lists, langs):
                cover.span(previous["span"][1], item["span"][0])
                part, group = (previous, item) if item["kind"] == "group" else (item, previous)
                union = union or group["kind"] == "group" and part.get("name") in group["members"]
            previous = item
        if p.level_group and not union and set(p.level_group["members"]) & set(p.levels):
            p.level_group = None   # "L1 block 37": the block already says which one
        return spans

    def room(self, level_spans: list[tuple[int, int]]) -> None:
        """One room, by number."""
        p, norm = self.p, self.norm
        number = self.meta.get("room_number_pattern") or DEFAULT_ROOM_NUMBER
        for pattern in self.langs.phrases("room_patterns"):
            match = rx(r"(?<![a-z0-9])" + pattern.replace("{n}", number)).search(norm)
            if match and not self.cover.taken(*match.span(1)):
                p.room_ref = match.group(1).upper()
                room_span = self.room_span = match.span()
                if any(has_word(norm[min(end, room_span[1]):max(start, room_span[0])], self.lists)
                       for start, end in level_spans):
                    p.flags.add("level_apart")      # "on L5 and in room 406": the asset's level, not the room's
                self.cover.take(match)
                self.hit("room", match.group(0), f"room number {p.room_ref}", "room")
                break

    def terms(self) -> tuple[str, ...]:
        """The asset class, the status and the maker. Returns the parameters a status or a maker already
        names: "status" next to a status value, "made by" next to a maker is the field's own name, not a
        second question."""
        p, norm, sem = self.p, self.norm, self.sem
        fields = self.meta.get("fields") or {}
        if (found := sem.lookup("asset_classes", norm)):
            p.klass = found[0]
            self.cover.take(*found[1])
            self.named += [m.span() for m in found[1]]
            self.hit("asset class", found[1][0].group(0), sem.label("asset_classes", found[0]), "klass")
        p.status = self.negated_term("status_values", "status", "status")
        if (found := sem.lookup("manufacturers", norm)):
            p.manufacturer = found[0]
            self.cover.take(*found[1])
            self.hit("manufacturer", found[1][0].group(0), found[0], "manufacturer")
        named = tuple(fields[key] for key, value in (("status", p.status), ("maker", p.manufacturer))
                      if value and fields.get(key))
        for name in named:
            self.cover.take(*sem.mentions_of("parameters", name, norm))
        return named

    def item_nouns(self) -> None:
        """Where the question names assets, by a class or an asset word (not the "unit" of "unit 401")."""
        sem, norm, room_span = self.sem, self.norm, self.room_span
        nouns = [m.span() for m in (sem.lookup("asset_classes", norm) or (None, []))[1]]
        self.nouns = sorted(nouns + [m.span() for m in sem.words("asset_words", norm)
                                     if not (room_span and room_span[0] <= m.start() < room_span[1])])

    def word_flags(self) -> None:
        """An asset word ("units") or a room word ("rooms") in the question."""
        p, room_span = self.p, self.room_span
        for section, flag in (("asset_words", "asset_word"), ("room_words", "room_word")):
            found_words = self.sem.words(section, self.norm)
            if flag == "asset_word" and room_span:
                # "unit 401": the word in front of a room number names the room, not an asset.
                found_words = [m for m in found_words if not room_span[0] <= m.start() < room_span[1]]
            if found_words:
                p.flags.add(flag)
                self.cover.take(*found_words)
                if flag == "asset_word":
                    self.named += [m.span() for m in found_words]
                if flag == "room_word":
                    p.said.setdefault("rooms", found_words[0].group(0))

    def levels_asked(self, level_spans: list[tuple[int, int]]) -> None:
        """ "level" in "level 4" names one; "floors" in "how many floors have ..." asks about floors.
        "floors L3 and L4" and "all floors" say where to look, they do not ask for floors."""
        p, norm, langs = self.p, self.norm, self.langs
        unnamed = [m for lang in langs.all for word in lang.flags.get("level_word", []) for m in mentions_all(norm, word)
                   if not any(start <= m.end() and m.start() <= end or not norm[m.end():start].strip() and m.end() <= start
                              or not norm[end:m.start()].strip() and end <= m.start() for start, end in level_spans)
                   and not any(said_all <= m.start() and not langs.unknown_words(norm[said_all:m.start()])
                               and not any(said_all <= start < m.start() for start, _ in self.nouns)
                               for said_all in self.everything)]
        if any(not any(flag == "where" and start <= m.start() and m.end() <= end for start, end, flag in self.kept)
               for m in unnamed):
            p.flags.add("levels")
            p.said.setdefault("levels", unnamed[0].group(0))
        if p.sort and unnamed and not p.ids and not (p.klass or "asset_word" in p.flags):
            # "which level is highest": a ranking of levels, not of assets. Nothing here can answer it.
            self.extra_unknown.append(p.said.pop("ranking", "ranking"))
            p.sort = p.limit = None


def refer_back(p: BuildingParsed, session: dict[str, Any], ones: str, which: str, there: str) -> None:
    """ "which ones", "the operating ones" and "there" after a list: the assets of the last answer."""
    if not (p.ids or p.room_ref or p.flags & {"one", "set"}):
        last, came_from = session.get("last_assets"), session.get("last_intent")
        listed = last is not None and (len(last) > 1 or came_from not in ONE_ASSET)
        said = ""
        if listed and which and (p.has_filter or p.has_level):
            said = which            # "show assets on L4", then "which ones are operating"
        elif listed and ones and p.has_filter and not p.has_level:
            said = ones             # "the operating ones": of those 8, not of the whole building
        elif there and not p.has_level:
            if last is not None and came_from in ("level_inventory", "room_contents"):
                said = there        # the last answer was all that is in one place
            else:
                p.unknown.append(there)
                p.flags.add("no_place")     # "there" with no place to point at: asked about, never guessed
        if said:
            p.flags.add("set")
            p.said["set"] = said
            p.hits.append({"kind": "pronoun", "said": said, "means": "the assets of the last answer"})


def pick(p: BuildingParsed, session: dict[str, Any]) -> tuple[str, str]:
    """The handler, after help and a known gap (the core's). The first rule that matches wins."""
    f = p.flags
    last = session.get("last_assets")
    has_last = last is not None          # an earlier answer listed assets (possibly none)
    assetish = bool(p.klass) or "asset_word" in f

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
