"""The building handlers as handler tools: tools an LLM can call with arguments instead of words.

Three tools, one per kind of answer:

- ``asset_info``       named assets, or the ones an earlier answer listed: details, one value, or where they are
- ``find_assets``      assets in a scope (the facility, levels, a room, an earlier answer), narrowed and ranked
- ``rooms_on_levels``  the rooms on one or more levels

A call runs the same handler a question would. ``reading_from_args`` builds the reading the rules would
have made from the words; ``call_from_reading`` goes the other way. Every chat turn records its call
(``handler_call`` in the turn's result), and the golden set checks that the call gives the same answer as
the question (``tests/test_handler_tools.py``).

Values are the pack's own: identifier fields from ``pack.json``, terms from ``glossary.json``. Levels are
free text, as a person would say them: a level the facility does not have is answered as such, and a name
that covers several levels is asked about. The tools keep no state: what "it" or "them" means is passed in
as ``asset_keys``, the keys an earlier answer returned.
"""
from __future__ import annotations

import json
import re
from typing import Any

from .reader import DEFAULT_ROOM_NUMBER, BuildingParsed
from agent_core.text import Cover, normalize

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
              + (". A name for several levels (" + ", ".join(groups) + ") is given as it is said: the tool asks "
                 "which of its levels is meant. Give the member levels instead only when the question names them "
                 "or says all of them" if groups else "")}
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
        "choose": {"type": "object", "description": "the answer is a question back: call again with one of these"},
        "checked": {"type": "boolean", "description": "false: nothing compared the arguments with the user's words"}}}
    hints = {"readOnlyHint": True, "openWorldHint": False}
    return [
        {"name": ASSET_INFO, "annotations": {"title": "Asset details, a value, or where", **hints}, "outputSchema": output,
         "description": "One or more assets, named by an identifier or taken from an earlier answer: their details, "
                        "one value of each, or the level and room they are in. Give ids or asset_keys. With "
                        "several asset_keys, only show=value with each=true answers for all of them; otherwise "
                        "it asks which one is meant (choose lists their ids: call again with ids). What is in a "
                        "room, or on a level, is find_assets.",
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
             "level_applies_to": choice(["asset"], "only when a room and a level are joined by and/or (\"on L5 "
                                                   "and in room 406\"): the level is where the asset is, not where "
                                                   "the room is. \"In room 406 on L5\" names the room on L5: "
                                                   "leave this out"),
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
             "group_by": choice(["level"], "count the assets on each level of the whole facility; nothing else "
                                           "may be given (class at most). For \"how many\" with any other "
                                           "condition, list the assets: the answer says how many"),
             "language": language}}},
        {"name": ROOMS, "annotations": {"title": "Rooms on levels", **hints}, "outputSchema": output,
         "description": "The rooms on one or more levels.",
         "inputSchema": {"type": "object", "additionalProperties": False, "required": ["levels"],
                         "properties": {"levels": levels, "language": language}}},
    ]


# ------------------------------------------------------ reading -> call
def call_from_reading(reading, intent: str, session: dict[str, Any], lang: str) -> dict[str, Any] | None:
    """The handler-tool call that gives the same answer as this reading. None for help, a known gap, no handler,
    and the router's own question about which level, which no handler tool gives. A handler that asks back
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


def _said_levels(p: BuildingParsed) -> list[str]:
    """Levels as words: the names, then a group as it was said, then a level that does not exist."""
    return list(p.levels) + ([p.level_group["alias"]] if p.level_group else []) \
        + ([p.level_unknown] if p.level_unknown else [])


# ------------------------------------------------------ call -> reading
def reading_from_args(pack, tool: str, args: dict[str, Any]) -> tuple[str, BuildingParsed, dict[str, Any], str]:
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
    p, state = BuildingParsed(norm=""), {}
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
        # A param asks for that value: with no show given, it is show=value.
        show = _one_of("show", args.get("show", "value" if "param" in args else "details"), sorted(SHOW))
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
            if "sort" not in args and limit == "all":
                pass                    # without sort every match is shown: "all" says nothing more
            elif "sort" not in args:
                raise ValueError("limit goes with sort: without sort, every match is shown")
            elif limit == "all":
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


def _levels(pack, p: BuildingParsed, said: Any) -> None:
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


# ------------------------------------------------- the LLM's own view
FROM_ANSWER = {"type": "boolean", "description": "about the assets the last answer listed: what 'it', 'them' or "
                                                 "'those' mean"}


def plan_tools(pack) -> list[dict[str, Any]]:
    """The tools as the LLM sees them: the same, except that it never sees asset keys.
    "It" and "them" are said with ``from_answer``; the agent puts in the keys it remembers."""
    said = [("Give ids or asset_keys.", "Give ids, or from_answer."),
            ("With several asset_keys,", "With several assets from the last answer,"),
            (" (choose lists their ids: call again with ids)", ""),
            ("with asset_keys and show=value", "with from_answer and show=value"),
            ("use find_assets with asset_keys", "use find_assets with from_answer")]
    out = []
    for tool in tools(pack):
        props = dict(tool["inputSchema"]["properties"])
        if props.pop("asset_keys", None) is not None:
            props["from_answer"] = FROM_ANSWER
        props.pop("language", None)       # the agent replies in the language of the question
        text = json.dumps({"name": tool["name"], "description": tool["description"],
                           "input_schema": {**tool["inputSchema"], "properties": props}}, ensure_ascii=False)
        for before, after in said:
            text = text.replace(before, after)
        if "asset_keys" in text:          # a description changed and this list did not
            raise RuntimeError(f'{tool["name"]}: the LLM view still names asset_keys')
        out.append(json.loads(text))
    return out


def call_from_plan(tool: str, args: dict[str, Any], session: dict[str, Any], lang: str) -> dict[str, Any]:
    """An LLM's call as the handler tool takes it: ``from_answer`` becomes the asset keys of the last answer.
    Raises LookupError when there is no earlier list for it to mean, ValueError for arguments that are
    not an object."""
    if not isinstance(args, dict):
        raise ValueError("the arguments must be a JSON object")
    if "asset_keys" in args:            # the LLM never sees keys: "them" is from_answer, which the agent resolves
        raise ValueError("asset_keys is not an argument the LLM gives; use from_answer")
    args = dict(args)
    earlier = args.pop("from_answer", False)
    if earlier is True:
        if session.get("last_assets") is None:
            raise LookupError("from_answer, but the last answer listed no assets")
        args["asset_keys"] = list(session["last_assets"])
    elif earlier is not False:
        raise ValueError("from_answer must be true or false")
    return {"tool": tool, "args": {**args, "language": lang}}


def plan_form(call: dict[str, Any], session: dict[str, Any]) -> dict[str, Any]:
    """A handler-tool call in the LLM's form: no language, and the last answer's keys as ``from_answer``."""
    args = {k: v for k, v in call["args"].items() if k != "language"}
    if "asset_keys" in args:
        if args.pop("asset_keys") != list(session.get("last_assets") or []):
            raise ValueError("the call names assets other than the last answer's")
        args["from_answer"] = True
    return {"tool": call["tool"], "args": args}


def call_with_reply(call: dict[str, Any], reply: dict[str, Any]) -> dict[str, Any]:
    """The call that asked "which level?" or "which one?", with the reply put in: the rest of the call (a
    status, an order the LLM added) stays as it was."""
    args = dict(call["args"])
    if reply.get("ids"):
        args.pop("asset_keys", None)
        args["ids"] = [{"field": name, "value": value} for name, value in reply["ids"]]
    else:
        group = reply.get("level_group")
        args["levels"] = list(reply.get("levels") or []) + ([group["alias"]] if group else [])
    return {"tool": call["tool"], "args": args}


def router_context(pack, session: dict[str, Any]) -> dict[str, Any]:
    """What the LLM is told: this site's words and how the handlers count.
    The glossary and the rules, never facility data (no asset, no value, no key)."""
    vocab = pack.semantic.vocab
    terms = lambda name: {term: {"label": entry.get("label", term), "aliases": entry.get("aliases", [])}
                          for term, entry in (vocab.get(name) or {}).items()}
    earlier = session.get("last_assets")
    return {
        "glossary": {name: terms(name) for name in ("asset_classes", "parameters", "status_values", "manufacturers")},
        "identifiers": [{"field": i["field"], "pattern": i.get("pattern", "")} for i in pack.meta.get("identifiers", [])],
        "levels": list(pack.semantic.level_names),
        "level_aliases": vocab.get("level_aliases") or {},
        "level_groups": {name: {"members": g.get("members", []), "aliases": g.get("aliases", [])}
                         for name, g in (vocab.get("level_groups") or {}).items()},
        "rankings": vocab.get("rankings") or [],
        "default_rank_field": vocab.get("default_rank_field"),
        "default_rank_limit": vocab.get("default_rank_limit", 5),
        "rules": [
            "A ranking without a limit shows default_rank_limit assets, or every match when a status, a numeric "
            "condition or a maker narrows the list.",
            "A ranking never cuts through a tie: every asset that shares the last place is shown.",
            "A ranking that asks for one (\"the worst unit\", \"which unit has the lowest ...\") shows 1: limit 1.",
            "A name for several levels (a level group, see level_groups) is given as it is said, and the tool asks "
            "which level is meant; list the member levels only when the question names them or says all of them.",
            "The data holds only what the glossary names. Anything else (history, cost, who did something, "
            "recalls, leaks, warranties) is not in it: then no tool fits.",
        ],
        "known_gaps": [{"id": gap["id"], "words": gap.get("words", [])} for gap in vocab.get("known_gaps") or []],
        "session": {"last_level": session.get("last_level"),
                    "last_answer_listed": None if earlier is None else len(earlier)},
    }


def describe(pack, tool: str, args: dict[str, Any], lang: str) -> str:
    """A call in plain words, for "did you mean ...?": what it asks, not what it would answer."""
    say = lambda key, **values: pack.languages.say(lang, key, **values)
    label = lambda section, value: pack.semantic.label(section, value, lang)
    if tool == ROOMS:
        return say("d_rooms", levels=say("scope_level", levels=", ".join(args.get("levels") or [])))
    if tool == ASSET_INFO:
        ids = ", ".join(str(i.get("value")) for i in args.get("ids") or [])
        of = ids or say("d_the_last")
        show = args.get("show", "details")
        if show == "value":
            key = "d_value_each" if args.get("each") else "d_value"
            return say(key, param=label("parameters", args.get("param") or ""), of=of)
        return say("d_location" if show == "location" else "d_details", of=of)
    parts = []
    if args.get("levels"):
        parts.append(say("scope_level", levels=", ".join(args["levels"])))
    if args.get("room"):
        parts.append(say("d_room", room=args["room"]))
    if args.get("asset_keys") is not None or args.get("from_answer"):
        parts.append(say("d_earlier"))
    status = args.get("status")
    if status:
        parts.append(say("f_status_not" if status.get("not") else "f_status",
                         value=label("status_values", status["value"])))
    t = args.get("threshold")
    if t:
        value = int(t["value"]) if isinstance(t["value"], float) and t["value"].is_integer() else t["value"]
        parts.append(f'{label("parameters", t["param"])} {t["op"]} {value}')
    if args.get("maker"):
        parts.append(say("f_maker", value=args["maker"]))
    s = args.get("sort")
    if s:
        field = label("parameters", s["field"])
        limit = args.get("limit")
        if limit == "all" or (limit is None and (status or t or args.get("maker"))):
            parts.append(say("d_rank_low_all" if s["dir"] == "asc" else "d_rank_high_all", field=field))
        else:
            n = limit or int(pack.semantic.vocab.get("default_rank_limit", 5))
            parts.append(say("f_rank_low" if s["dir"] == "asc" else "f_rank_high", field=field, n=n))
    if args.get("group_by"):
        parts.append(say("d_by_level"))
    return say("d_find", conditions=", ".join(parts) or say("scope_all"))


# ------------------------------------------------------------ compare
ONE_ASSET = ("asset_lookup", "asset_param", "asset_location", "set_param")
KIND = {"level_inventory": "find", "room_contents": "find", "facility_inventory": "find", "asset_filter": "find",
        "asset_lookup": "details", "asset_location": "location", "asset_param": "value", "set_param": "value each",
        "level_rooms": "rooms"}


def facts(pack, tool: str, args: dict[str, Any]) -> frozenset:
    """What a call asks, as plain values: two calls with the same facts give the same answer. The reply's
    language is not a fact, nor is a class that only names the assets, or that every asset has. A ranking
    carries the number it shows, as the handler counts it: all when a status, a condition or a maker
    narrows the list, the pack's default otherwise. Raises ValueError as ``reading_from_args`` does."""
    intent, p, _, _ = reading_from_args(pack, tool, args)
    # "intent" says how the handler shows the answer (a list, or a count per level); "kind" says what it
    # answers. Two calls of one kind with the same conditions show the same assets.
    out: set[tuple] = {("intent", intent), ("kind", KIND.get(intent, intent))}
    out |= {("id", name, value) for name, value in p.ids}
    out |= {("level", name) for name in p.levels}
    if p.level_group:
        out.add(("level_group", p.level_group["group"]))
    if p.level_unknown:
        out.add(("level_unknown", normalize(p.level_unknown)))
    if p.room_ref:
        out.add(("room", p.room_ref))
    if p.klass and intent not in ONE_ASSET and len(pack.semantic.vocab.get("asset_classes") or {}) > 1:
        out.add(("class", p.klass))
    if p.status:
        out.add(("status", p.status[0], bool(p.status[1])))
    if p.threshold:
        out.add(("threshold", p.threshold[0], p.threshold[1], float(p.threshold[2])))
    if p.manufacturer:
        out.add(("maker", p.manufacturer))
    if p.sort:
        narrowed = p.status or p.threshold or p.manufacturer or "every" in p.flags
        out.add(("sort", *p.sort))
        out.add(("limit", p.limit or ("all" if narrowed else int(pack.semantic.vocab.get("default_rank_limit", 5)))))
    if p.param and intent in ("asset_param", "set_param"):
        out.add(("param", p.param))
    if p.flags & {"set", "one"}:
        out.add(("earlier",))
    if "same" in p.flags and len(p.ids) > 1:       # "the same asset" says something only of several ids
        out.add(("same",))
    if "level_apart" in p.flags:
        out.add(("level_apart",))
    return frozenset(out)


def missing(pack, parsed: BuildingParsed, have: frozenset) -> list[str]:
    """What the rules read in a question that a call with the facts ``have`` leaves out or changes."""
    p, kinds = parsed, {fact[0] for fact in have}
    intent = next(fact[1] for fact in have if fact[0] == "intent")
    level_ok = (all(("level", name) in have for name in p.levels)
                and (not p.level_group or ("level_group", p.level_group["group"]) in have
                     or all(("level", m) in have for m in p.level_group["members"]))
                and (not p.level_unknown or ("level_unknown", normalize(p.level_unknown)) in have))
    kept = {
        "ids": lambda: all(("id", name, value) in have for name, value in p.ids),
        "level": lambda: level_ok,
        "room": lambda: ("room", p.room_ref) in have,
        "rooms": lambda: intent == "level_rooms",                  # a question about rooms as such
        "levels": lambda: intent == "facility_inventory" or bool(kinds & {"level", "level_group"}),
        "klass": lambda: len(pack.semantic.vocab.get("asset_classes") or {}) < 2 or ("class", p.klass) in have,
        "status": lambda: ("status", p.status[0], bool(p.status[1])) in have,
        "threshold": lambda: ("threshold", p.threshold[0], p.threshold[1], float(p.threshold[2])) in have,
        "manufacturer": lambda: ("maker", p.manufacturer) in have,
        "ranking": lambda: ("sort", *p.sort) in have,
        # A parameter is kept when it is asked for, or when a condition or a ranking is about it.
        "param": lambda: ("param", p.param) in have or any(f[0] in ("threshold", "sort") and f[1] == p.param
                                                           for f in have),
        "set": lambda: ("earlier",) in have,
        "one": lambda: ("earlier",) in have,
    }
    return [slot for slot in sorted(p.slots()) if slot in kept and not kept[slot]()]


def numbers(args: dict[str, Any]) -> set[str]:
    """Every number a call's arguments carry: in level names, identifiers, a room, a condition, a limit. Not
    in asset keys, which are the system's names and may hold any digit."""
    said = [v for k, v in args.items() if k not in ("asset_keys", "language")]
    return set(re.findall(r"[0-9]+", json.dumps(said, ensure_ascii=False)))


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
