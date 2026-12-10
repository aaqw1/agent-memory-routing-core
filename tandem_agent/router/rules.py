"""Deterministic router: question -> entities -> intent.

No model is involved. The semantic layer turns words into facility terms, the
session layer turns pronouns into the things just discussed, and a fixed rule
order picks one intent. Every decision is written to the trace with the reason.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..memory.semantic import SemanticMemory
from ..text import CJK, mentions, normalize

ROOM_PATTERNS = [
    r"(?<![a-z0-9])(?:room|rm|unit|office|suite|space)\s*#?\s*([a-z]?\d{3}[a-z]?)(?![a-z0-9])",
    "(?<![a-z0-9])([a-z]?\\d{3}[a-z]?)\\s*号?\\s*(?:房间|室)",
    "(?:房间|室)\\s*([a-z]?\\d{3}[a-z]?)(?![a-z0-9])",
]
ASK_WHERE = re.compile(
    r"\bwhere\b|\bwhich (?:room|level|floor)\b|\bwhat (?:room|level|floor)\b|\blocated\b|\blocation\b"
    "|在哪|哪个房间|哪层|哪一层|位置")
ASK_COUNT = re.compile(r"\bhow many\b|\bcount\b|\bnumber of\b|多少|几个|几台")
ASK_LIST = re.compile(
    r"\b(?:list|show|find|display|give me|what are|which|what s on|what is on|anything on)\b|\ball\b"
    "|列出|显示|有哪些|哪些|查找|所有|全部")
ASK_HELP = re.compile(r"^\s*help\s*$|\bwhat can you (?:do|answer)\b|你能做什么|帮助|怎么用")
ONE = re.compile(
    r"\b(?:it|its|this one|that one|this asset|that asset|this unit|that unit)\b"
    "|它(?!们)|这个设备|这台|该设备")
SET = re.compile(r"\b(?:them|they|these|those|their)\b|它们|这些|其中")
LEVEL_WORD = re.compile(r"\b(?:level|floor|storey)\b|楼层|哪层")
UNDER = [r"(?:under|below|less than|fewer than|lower than|at most|within|no more than|<=?)\s*(\d+)",
         "(?:不到|少于|小于|低于)\\s*(\\d+)", "(\\d+)\\s*(?:年|分)?\\s*(?:以内|以下|之内)"]
OVER = [r"(?:over|above|more than|greater than|higher than|at least|>=?)\s*(\d+)",
        "(?:超过|大于|多于|高于)\\s*(\\d+)", "(\\d+)\\s*(?:年|分)?\\s*以上"]
SORTS = [
    (r"\b(?:worst|lowest|poorest)\b|最差|最低", None, "asc"),
    (r"\b(?:best|highest)\b|最好|最高", None, "desc"),
    (r"\boldest\b|最老|最旧", "YRBuilt", "asc"),
    (r"\bnewest\b|最新", "YRBuilt", "desc"),
    (r"\bsoonest\b|\bshortest\b|最短", "RemainLife", "asc"),
]


@dataclass
class Parsed:
    text: str
    norm: str
    lang: str
    ids: list[tuple[str, str]] = field(default_factory=list)   # (field, value)
    klass: tuple | None = None
    param: tuple | None = None
    status: tuple | None = None
    manufacturer: tuple | None = None
    levels: list[str] = field(default_factory=list)
    level_group: dict | None = None
    level_unknown: str | None = None
    room_ref: str | None = None
    threshold: tuple | None = None      # (field, op, number)
    sort: tuple | None = None           # (field, direction)
    limit: int | None = None
    gap: dict | None = None
    flags: set[str] = field(default_factory=set)
    hits: list[dict[str, str]] = field(default_factory=list)   # semantic trace

    @property
    def has_filter(self) -> bool:
        return bool(self.status or self.threshold or self.sort or self.manufacturer)


def parse(text: str, norm: str, semantic: SemanticMemory, identifiers: list[dict[str, str]]) -> Parsed:
    p = Parsed(text=text, norm=norm, lang="zh" if CJK.search(text) else "en")

    def hit(kind: str, said: str, means: str) -> None:
        p.hits.append({"kind": kind, "said": said, "means": means})

    for spec in identifiers:
        for match in re.finditer(spec["pattern"], norm):
            value = re.sub(r"\s+", "", match.group(0)).upper()
            if (spec["field"], value) not in p.ids:
                p.ids.append((spec["field"], value))
                hit("identifier", match.group(0), f"{spec['field']} {value}")

    if (found := semantic.find_class(norm)):
        p.klass = found
        hit("asset class", found[2].group(0), semantic.label("asset_classes", found[0]))
    if (found := semantic.find_param(norm)):
        p.param = found
        hit("parameter", found[2].group(0), found[0])
    if (found := semantic.find_status(norm)):
        p.status = found
        hit("status", found[1], ("not " if found[2] else "") + found[0])
    if (found := semantic.find_manufacturer(norm)):
        p.manufacturer = found
        hit("manufacturer", found[2].group(0), found[0])
    if (gap := semantic.find_gap(norm)):
        p.gap = gap
        hit("known gap", gap["word"], gap.get("id", "gap"))

    level = semantic.find_level(norm)
    if level and "name" in level:
        p.levels = [level["name"]]
        hit("level", level["alias"], level["name"])
    elif level and "group" in level:
        p.level_group = level
        hit("level group", level["alias"], f"{level['group']} = {', '.join(level['members'])}")
    elif level:
        p.level_unknown = level["unknown"]
        hit("level", level["alias"], f"{level['unknown']} (not in this facility)")

    for pattern in ROOM_PATTERNS:
        if (match := re.search(pattern, norm)):
            p.room_ref = match.group(1).upper()
            hit("room", match.group(0), f"room number {p.room_ref}")
            break

    for pattern in UNDER:
        if (match := re.search(pattern, norm)):
            p.threshold = ("<=", int(match.group(1)))
            break
    else:
        for pattern in OVER:
            if (match := re.search(pattern, norm)):
                p.threshold = (">=", int(match.group(1)))
                break
    if p.threshold:
        if p.param and p.param[0] in ("RemainLife", "HealthScore", "DesignLife"):
            target = p.param[0]
        elif re.search(r"\byears?\b|\byrs?\b|年", norm):
            target = "RemainLife"
        else:
            target = None
        if target:
            p.threshold = (target, *p.threshold)
            hit("threshold", f"{p.threshold[1]} {p.threshold[2]}", target)
        else:
            p.threshold = None

    for pattern, default_field, direction in SORTS:
        if re.search(pattern, norm):
            sort_field = default_field or (p.param[0] if p.param else "HealthScore")
            p.sort = (sort_field, direction)
            hit("ranking", direction, sort_field)
            break
    if p.sort and (match := re.search(
            r"(?:\btop\s+|前\s*)(\d{1,2})|(?<![a-z0-9])(\d{1,2})\s+(?:assets|units|hrus|worst|best|lowest|highest|oldest|newest)\b",
            norm)):
        p.limit = int(match.group(1) or match.group(2))

    checks = {"where": ASK_WHERE, "count": ASK_COUNT, "list": ASK_LIST, "help": ASK_HELP,
              "one": ONE, "set": SET, "level_word": LEVEL_WORD}
    p.flags = {name for name, rx in checks.items() if rx.search(norm)}
    if semantic.has_any("asset_words", norm):
        p.flags.add("asset_word")
    if semantic.has_any("room_words", norm):
        p.flags.add("room_word")
    return p


def decide(p: Parsed, session: dict[str, Any]) -> tuple[str, str]:
    """Pick one intent. Returns (intent, reason). Order matters and is documented."""
    f = p.flags
    last = session.get("last_assets") or []
    assetish = bool(p.klass) or "asset_word" in f

    if "help" in f:
        return "help", "asked what the agent can do"
    if p.gap and not p.ids:
        return "known_gap", f"'{p.gap['word']}' is a known gap of this facility"
    if p.ids or ("one" in f and last and not p.room_ref and not p.levels):
        why = "an asset identifier was given" if p.ids else "'it' refers to the asset from the last answer"
        if "where" in f:
            return "asset_location", why + " and the question asks where"
        if p.param and not (p.threshold or p.sort):
            return "asset_param", why + f" and asks for one value ({p.param[0]})"
        return "asset_lookup", why
    if "set" in f and last and (p.has_filter or p.param or "count" in f or assetish):
        if p.param and not p.has_filter:
            return "set_param", f"'them' refers to the {len(last)} assets from the last answer"
        return "asset_filter", f"filter the {len(last)} assets from the last answer"
    if p.room_ref:
        if p.has_filter:
            return "asset_filter", f"filter inside room {p.room_ref}"
        return "room_contents", f"room {p.room_ref} was named"
    if p.has_filter:
        return "asset_filter", "a status / threshold / ranking / manufacturer filter was given"
    if p.levels or p.level_group or p.level_unknown:
        if "room_word" in f and not assetish:
            return "level_rooms", "a level was named and the question is about rooms"
        return "level_inventory", "a level was named"
    if assetish and ("count" in f or "list" in f):
        if "level_word" in f:
            return "clarify_level", "asks about a level without saying which"
        return "facility_inventory", "asks for the whole inventory"
    return "fallback", "no rule matched"


def is_option_reply(norm: str, options: list[str]) -> str | None:
    """Match a reply to an open clarification: an option name, its number, or 'all'."""
    if re.fullmatch(r"(?:all|all of them|both|any|全部|都要|所有)", norm):
        return "*"
    if re.fullmatch(r"\d{1,2}", norm) and 1 <= int(norm) <= len(options):
        return options[int(norm) - 1]
    for option in sorted(options, key=len, reverse=True):
        if mentions(norm, option):
            return option
    partial = [o for o in options if len(norm) >= 3 and norm in normalize(o)]
    return partial[0] if len(partial) == 1 else None
