"""The building handlers as skills: MCP tools an LLM can call with arguments instead of words.

Three tools, one per kind of answer:

- ``asset_info``       named assets, or the ones an earlier answer listed: details, one value, or where they are
- ``find_assets``      assets in a scope (the facility, levels, a room, an earlier answer), narrowed and ranked
- ``rooms_on_levels``  the rooms on one or more levels

A call runs the same handler a question would. ``reading_from_args`` builds the reading the rules would
have made from the words; ``call_from_reading`` goes the other way. Every chat turn records its call
(``skill_call`` in the turn's result), and the golden set checks that the call gives the same answer as
the question (``tests/test_skills.py``).

Values are the pack's own: identifier fields from ``pack.json``, terms from ``glossary.json``. Levels are
free text, as a person would say them: a level the facility does not have is answered as such, and a name
that covers several levels is asked about. The tools keep no state: what "it" or "them" means is passed in
as ``asset_keys``, the keys an earlier answer returned.
"""
from __future__ import annotations

import re
from typing import Any

from ...router.rules import DEFAULT_ROOM_NUMBER, Parsed
from ...text import Cover, normalize

ASSET_INFO, FIND_ASSETS, ROOMS = "asset_info", "find_assets", "rooms_on_levels"
SHOW = {"details": "asset_lookup", "location": "asset_location", "value": "asset_param"}
FIND = ("level_inventory", "room_contents", "facility_inventory", "asset_filter")
OPS = ("<", "<=", ">", ">=")
ARGS = {
    ASSET_INFO: {"ids", "asset_keys", "same_asset", "show", "param", "each", "class", "language"},
    FIND_ASSETS: {"levels", "room", "asset_keys", "level_applies_to", "class", "status", "threshold", "maker",
                  "sort", "limit", "group_by", "language"},
    ROOMS: {"levels", "language"},
}


# ------------------------------------------------------------------ schema
def tools(pack) -> list[dict[str, Any]]:
    terms = lambda section: sorted(pack.semantic.vocab.get(section) or {})
    choice = lambda values, text: {"type": "string", "enum": values, "description": text}
    numeric = [name for name in terms("parameters") if pack.semantic.numeric(name)]
    groups = sorted({alias for entry in (pack.semantic.vocab.get("level_groups") or {}).values()
                     for alias in entry.get("aliases", [])})
    language = choice([lang.code for lang in pack.languages.all], "the language of the reply")
    keys = {"type": "array", "items": {"type": "string"},
            "description": "the asset_keys an earlier answer returned: the assets 'it' or 'them' means"}
    levels = {"type": "array", "items": {"type": "string"}, "minItems": 1,
              "description": "levels as a person names them. This facility: " + ", ".join(pack.semantic.level_names)
              + (". A name for several levels (" + ", ".join(groups) + ") is asked about" if groups else "")}
    klass = choice(terms("asset_classes"), "only assets of this class")
    noun = choice(terms("asset_classes"), "the word the reply uses for them; it does not filter (to keep one "
                                          "class of an earlier answer, use find_assets with asset_keys)")
    output = {"type": "object", "required": ["text"], "properties": {
        "text": {"type": "string", "description": "the answer as the agent words it"},
        "assets": {"type": "array", "items": {"type": "object"}, "description": "the assets the answer shows"},
        "asset_keys": {"type": "array", "items": {"type": "string"},
                       "description": "pass these as asset_keys to ask about the same assets again"},
        "rooms": {"type": "array", "items": {"type": "object"}},
        "levels": {"type": "array", "items": {"type": "string"}},
        "choose": {"type": "object", "description": "the answer is a question back: call again with one of these"}}}
    hints = {"readOnlyHint": True, "openWorldHint": False}
    return [
        {"name": ASSET_INFO, "annotations": {"title": "Asset details, a value, or where", **hints}, "outputSchema": output,
         "description": "One or more assets, named by an identifier or taken from an earlier answer: their details, "
                        "one value of each, or the level and room they are in. Give ids or asset_keys. With "
                        "several asset_keys, only show=value with each=true answers for all of them; otherwise "
                        "it asks which one is meant (choose lists their ids: call again with ids).",
         "inputSchema": {"type": "object", "additionalProperties": False, "properties": {
             "ids": {"type": "array", "minItems": 1, "items": {
                 "type": "object", "additionalProperties": False, "required": ["field", "value"], "properties": {
                     "field": choice([i["field"] for i in pack.meta.get("identifiers", [])], "which identifier"),
                     "value": {"type": "string"}}}},
             "asset_keys": keys,
             "same_asset": {"type": "boolean", "description": "the ids are meant as one asset; say so if they are not"},
             "show": choice(sorted(SHOW), "what to tell about them (default details)"),
             "param": choice(terms("parameters"), "the value to give, with show=value"),
             "each": {"type": "boolean", "description": "with asset_keys and show=value: a value for every one of "
                                                        "them, instead of asking which one is meant"},
             "class": noun, "language": language}}},
        {"name": FIND_ASSETS, "annotations": {"title": "Find, filter and rank assets", **hints}, "outputSchema": output,
         "description": "Assets in a scope (the whole facility when none is given; levels, a room, or an earlier "
                        "answer), narrowed by class, status, a numeric condition and maker, and ranked by a value.",
         "inputSchema": {"type": "object", "additionalProperties": False, "properties": {
             "levels": levels,
             "room": {"type": "string", "description": "a room number, like 401"},
             "asset_keys": keys,
             "level_applies_to": choice(["asset"], "with a room and a level: the level is where the asset is, "
                                                   "not where the room is"),
             "class": klass,
             "status": {"type": "object", "additionalProperties": False, "required": ["value"], "properties": {
                 "value": choice(terms("status_values"), "a status"),
                 "not": {"type": "boolean", "description": "every status but this one"}}},
             "threshold": {"type": "object", "additionalProperties": False, "required": ["param", "op", "value"],
                           "properties": {"param": choice(numeric, "a numeric value"), "op": choice(list(OPS), ""),
                                          "value": {"type": "number"}}},
             "maker": choice(terms("manufacturers"), "only assets from this manufacturer"),
             "sort": {"type": "object", "additionalProperties": False, "required": ["field", "dir"], "properties": {
                 "field": choice(numeric, "rank by this value"), "dir": choice(["asc", "desc"], "asc: lowest first")}},
             "limit": {"anyOf": [{"type": "integer", "minimum": 1}, {"type": "string", "enum": ["all"]}],
                       "description": "with sort: how many to show; all for the whole list in that order"},
             "group_by": choice(["level"], "count the assets on each level (with class at most)"),
             "language": language}}},
        {"name": ROOMS, "annotations": {"title": "Rooms on levels", **hints}, "outputSchema": output,
         "description": "The rooms on one or more levels.",
         "inputSchema": {"type": "object", "additionalProperties": False, "required": ["levels"],
                         "properties": {"levels": levels, "language": language}}},
    ]


# ------------------------------------------------------ reading -> call
def call_from_reading(reading, intent: str, session: dict[str, Any], lang: str) -> dict[str, Any] | None:
    """The skill call that gives the same answer as this reading. None for help, a known gap, no handler,
    and the router's own question about which level, which are not a skill's. A handler that asks back
    or a playbook that refuses still has a call: it gives the same question or refusal."""
    p, args = reading.parsed, {}
    last = list(session.get("last_assets") or [])
    if intent in ("asset_lookup", "asset_param", "asset_location", "set_param"):
        tool = ASSET_INFO
        if p.ids:
            args["ids"] = [{"field": name, "value": value} for name, value in p.ids]
        else:
            args["asset_keys"] = last
        if "same" in p.flags:
            args["same_asset"] = True
        args["show"] = {"asset_lookup": "details", "asset_location": "location"}.get(intent, "value")
        if intent in ("asset_param", "set_param"):
            args["param"] = p.param
        if intent == "set_param":
            args["each"] = True
        if p.klass:
            args["class"] = p.klass
    elif intent == "level_rooms":
        tool, args = ROOMS, {"levels": _said_levels(p)}
    elif intent in FIND:
        tool = FIND_ASSETS
        if p.has_level:
            args["levels"] = _said_levels(p)
        if p.room_ref:
            args["room"] = p.room_ref
        if intent == "asset_filter" and "set" in p.flags:
            args["asset_keys"] = last
        if "level_apart" in p.flags:
            args["level_applies_to"] = "asset"
        if p.klass:
            args["class"] = p.klass
        if p.status:
            args["status"] = {"value": p.status[0], "not": bool(p.status[1])}
        if p.threshold:
            args["threshold"] = {"param": p.threshold[0], "op": p.threshold[1], "value": p.threshold[2]}
        if p.manufacturer:
            args["maker"] = p.manufacturer
        if p.sort:
            args["sort"] = {"field": p.sort[0], "dir": p.sort[1]}
        if p.limit:
            args["limit"] = p.limit
        elif "every" in p.flags:
            args["limit"] = "all"
        if intent == "facility_inventory":
            args["group_by"] = "level"
    else:
        return None
    args["language"] = lang
    return {"tool": tool, "args": args}


def _said_levels(p: Parsed) -> list[str]:
    """Levels as words: the names, then a group as it was said, then a level that does not exist."""
    return list(p.levels) + ([p.level_group["alias"]] if p.level_group else []) \
        + ([p.level_unknown] if p.level_unknown else [])


# ------------------------------------------------------ call -> reading
def reading_from_args(pack, tool: str, args: dict[str, Any]) -> tuple[str, Parsed, dict[str, Any], str]:
    """(intent, reading, session keys, language) for a call. Raises ValueError, naming what is allowed,
    for an argument the tool does not take or a value the pack does not know."""
    if tool not in ARGS:
        raise ValueError(f'no tool named "{tool}" (tools: {", ".join(ARGS)})')
    if not isinstance(args, dict):
        raise ValueError("the arguments must be a JSON object")
    extra = sorted(set(args) - ARGS[tool])
    if extra:
        raise ValueError(f'{tool} does not take {", ".join(extra)} (it takes: {", ".join(sorted(ARGS[tool]))})')
    terms = lambda section: sorted(pack.semantic.vocab.get(section) or {})
    codes = [lang.code for lang in pack.languages.all]
    lang = _one_of("language", args.get("language", codes[0]), codes)
    p, state = Parsed(norm=""), {}
    if tool == ASSET_INFO:
        ids, keys = args.get("ids"), args.get("asset_keys")
        if (ids is None) == (keys is None):
            raise ValueError("asset_info needs either ids or asset_keys")
        if ids is not None:
            fields = [i["field"] for i in pack.meta.get("identifiers", [])]
            if not isinstance(ids, list) or not ids:
                raise ValueError("ids must be a list of {field, value}")
            for item in ids:
                if not isinstance(item, dict) or set(item) != {"field", "value"}:
                    raise ValueError("each id is {field, value}")
                value = re.sub(r"\s+", "", _text("value", item["value"])).upper()     # as the rules read "HRU 409"
                p.ids.append((_one_of("field", item["field"], fields), value))
        else:
            state["last_assets"] = _keys(keys)
        if _flag(args, "same_asset"):
            if ids is None:
                raise ValueError("same_asset goes with ids, not with asset_keys")
            p.flags.add("same")
        show = _one_of("show", args.get("show", "details"), sorted(SHOW))
        intent = SHOW[show]
        if show == "value":
            p.param = _one_of("param", args.get("param"), terms("parameters"))
            if _flag(args, "each"):
                if ids is not None:
                    raise ValueError("each goes with asset_keys, not with ids")
                intent = "set_param"
        elif "param" in args or "each" in args:
            raise ValueError("param and each go with show=value")
        if ids is None:
            p.flags.add("set" if intent == "set_param" else "one")
    elif tool == ROOMS:
        _levels(pack, p, args.get("levels"))
        intent = "level_rooms"
    else:
        if "levels" in args:
            _levels(pack, p, args["levels"])
        if "room" in args:
            p.room_ref = _room(pack, args["room"])
        if "asset_keys" in args:
            state["last_assets"] = _keys(args["asset_keys"])
            p.flags.add("set")
        if "level_applies_to" in args:
            _one_of("level_applies_to", args["level_applies_to"], ["asset"])
            if not (p.room_ref and p.has_level):
                raise ValueError("level_applies_to goes with a room and a level")
            p.flags.add("level_apart")
        if "status" in args:
            status = _object("status", args["status"], {"value", "not"}, {"value"})
            p.status = (_one_of("status value", status["value"], terms("status_values")), _flag(status, "not"))
        if "threshold" in args:
            t = _object("threshold", args["threshold"], {"param", "op", "value"}, {"param", "op", "value"})
            numeric = [name for name in terms("parameters") if pack.semantic.numeric(name)]
            p.threshold = (_one_of("threshold param", t["param"], numeric), _one_of("op", t["op"], list(OPS)),
                           _number("threshold value", t["value"]))
        if "maker" in args:
            p.manufacturer = _one_of("maker", args["maker"], terms("manufacturers"))
        if "sort" in args:
            s = _object("sort", args["sort"], {"field", "dir"}, {"field", "dir"})
            numeric = [name for name in terms("parameters") if pack.semantic.numeric(name)]
            p.sort = (_one_of("sort field", s["field"], numeric), _one_of("dir", s["dir"], ["asc", "desc"]))
        if "limit" in args:
            limit = args["limit"]
            if isinstance(limit, float) and limit.is_integer():
                limit = int(limit)
            if "sort" not in args:
                raise ValueError("limit goes with sort: without sort, every match is shown")
            if limit == "all":
                p.flags.add("every")
            elif isinstance(limit, int) and not isinstance(limit, bool) and limit >= 1:
                p.limit = limit
            else:
                raise ValueError('limit is a whole number from 1, or "all"')
        narrowed = bool(p.status or p.threshold or p.manufacturer or p.sort or p.limit or p.flags & {"set", "every",
                                                                                                    "level_apart"})
        if "group_by" in args:
            _one_of("group_by", args["group_by"], ["level"])
            if narrowed or p.has_level or p.room_ref:
                raise ValueError("group_by counts the whole facility: it goes with class only")
            intent = "facility_inventory"
        elif p.room_ref and not p.has_level and not narrowed:
            intent = "room_contents"
        elif p.has_level and not p.room_ref and not narrowed:
            intent = "level_inventory"
        else:
            intent = "asset_filter"
    if "class" in args:
        p.klass = _one_of("class", args["class"], terms("asset_classes"))
    return intent, p, state, lang


def _levels(pack, p: Parsed, said: Any) -> None:
    if not isinstance(said, list) or not said:
        raise ValueError("levels must be a list of level names")
    for entry in said:
        name = _text("level", entry)
        if name in pack.semantic.level_names:
            items = [{"kind": "name", "name": name}]
        else:
            text = normalize(name)
            items = pack.semantic.find_levels(text, pack.languages)
            if items:
                # "not L4", "L4 and above": a level with more around it is not just a level.
                cover = Cover(text)
                for item in items:
                    cover.span(*item["span"])
                extra = pack.languages.unknown_words(cover.rest().replace("-", " "))
                if extra:
                    raise ValueError(f'"{name}" says more than a level ({", ".join(extra)}): give the level alone')
            else:
                items = [{"kind": "unknown", "label": name}]
        if len(items) != 1:
            raise ValueError(f'"{name}" names more than one level: give one per entry')
        item = items[0]
        if item["kind"] == "name":
            if item["name"] not in p.levels:
                p.levels.append(item["name"])
        elif item["kind"] == "group":
            if p.level_group:
                raise ValueError("one name for several levels at a time")
            p.level_group = {"group": item["group"], "members": item["members"], "alias": item["said"]}
        else:
            if p.level_unknown:
                raise ValueError("one level that is not in the facility at a time")
            p.level_unknown = item["label"]


def _one_of(name: str, value: Any, allowed: list[str]) -> str:
    if value not in allowed:
        raise ValueError(f'{name} "{value}" is not one of: {", ".join(allowed)}')
    return value


def _text(name: str, value: Any) -> str:
    if not isinstance(value, (str, int)) or isinstance(value, bool) or not str(value).strip():
        raise ValueError(f"{name} must be text")
    return str(value).strip()


def _room(pack, value: Any) -> str:
    """One room number, as the rules read one: "401", "Room 401" and "office unit 401" are room 401."""
    said = normalize(_text("room", value))
    number = pack.meta.get("room_number_pattern") or DEFAULT_ROOM_NUMBER
    if re.fullmatch(number, said):
        return said.upper()
    found = {m.group(1) for pattern in pack.languages.phrases("room_patterns")
             for m in re.finditer(r"(?<![a-z0-9])" + pattern.replace("{n}", number), said)}
    if len(found) == 1 and len(re.findall(r"\d+", said)) == 1:
        return found.pop().upper()
    raise ValueError(f'room is one room number, like 401 ("{value}" is not)')


def _keys(value: Any) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(k, str) for k in value):
        raise ValueError("asset_keys must be a list of the keys an earlier answer returned")
    return list(value)


def _flag(args: dict[str, Any], name: str) -> bool:
    value = args.get(name, False)
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be true or false")
    return value


def _number(name: str, value: Any) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ValueError(f"{name} must be a number")
    return value


def _object(name: str, value: Any, allowed: set[str], required: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict) or not required <= set(value) or not set(value) <= allowed:
        raise ValueError(f'{name} is an object with {", ".join(sorted(required))}'
                         + (f' (and optionally {", ".join(sorted(allowed - required))})' if allowed - required else ""))
    return value


# ------------------------------------------------------------- output
def output(result: dict[str, Any]) -> dict[str, Any]:
    """What a call returns to an MCP client: the answer, what it shows, and the keys to ask about it again."""
    reply = result["reply"]
    viewer = reply.get("viewer_action") or {}
    out: dict[str, Any] = {"text": reply["text"], "assets": viewer.get("assets", []),
                           "rooms": viewer.get("rooms", []), "levels": viewer.get("levels", [])}
    if result.get("listed") is not None:
        out["asset_keys"] = result["listed"]
    if reply.get("options"):
        out["choose"] = {"options": reply["options"]}
    return out
