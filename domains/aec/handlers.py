"""Building handlers: one method per intent. Each answers only through tool calls.

``Handlers`` is mixed into the turn object, which supplies ``tool()``,
``say()``, ``label()``, ``step()``, ``session`` and ``pack`` (see
``router/handlers.py`` for what every domain gets).

Nothing here names a property of a particular data source: which field is the
identifier, the tag, the status or the maker comes from ``pack.json``
(``fields``), and every sentence comes from this domain's ``locale/``.
"""
from __future__ import annotations

from typing import Any

from agent_core.router.handlers import CoreHandlers, ToolResultError
from agent_core.router.rules import option_reply, parse
from .reader import BuildingParsed
from agent_core.text import Cover, fold

MAX_LINES = 12
DEFAULT_FIELDS = {"id": "id", "tag": "name", "status": "status", "maker": "manufacturer", "summary": []}


class Handlers(CoreHandlers):
    # ------------------------------------------------------------ formatting
    @property
    def fields(self) -> dict[str, Any]:
        return {**DEFAULT_FIELDS, **(self.pack.meta.get("fields") or {})}

    @staticmethod
    def value(asset: dict, name: str) -> Any:
        return (asset.get("properties") or {}).get(name, (asset.get("source") or {}).get(name))

    def aid(self, asset: dict) -> str:
        return str(self.value(asset, self.fields["id"]) or "")

    def tag(self, asset: dict) -> str:
        return str(self.value(asset, self.fields["tag"]) or "")

    def shown(self, name: str, value: Any) -> Any:
        """A raw value as the user reads it: status values use the glossary's label."""
        return self.label("status_values", str(value)) if name == self.fields["status"] else value

    def asset_item(self, a: dict) -> dict:
        return {"kind": "asset", "key": a["key"], "id": self.aid(a), "label": f"{self.aid(a)} {self.tag(a)}".strip(),
                "sub": f'{a.get("level", "")} | {", ".join(a.get("rooms") or []) or self.say("no_room")}',
                "status": str(self.value(a, self.fields["status"]) or "")}

    def asset_line(self, a: dict) -> str:
        parts = [f"{self.aid(a)} {self.tag(a)}".strip(), str(a.get("level")),
                 ", ".join(a.get("rooms") or []) or self.say("no_room_paren"),
                 str(self.shown(self.fields["status"], self.value(a, self.fields["status"])))]
        parts += [self.pack.semantic.short(name, self.value(a, name), self.lang) for name in self.fields["summary"]]
        return "- " + " | ".join(parts)

    def asset_list(self, assets: list[dict]) -> str:
        lines = [self.asset_line(a) for a in assets[:MAX_LINES]]
        if len(assets) > MAX_LINES:
            lines.append(self.say("more", n=len(assets) - MAX_LINES))
        return "\n".join(lines)

    def noun(self, p: BuildingParsed, n: int) -> str:
        if p.klass:
            return self.label("asset_classes", p.klass) + ("" if n == 1 else self.pack.languages.plural(self.lang))
        return self.say("asset_one" if n == 1 else "asset_many")

    def assets_result(self, assets: list[dict], text: str, extra: dict | None = None) -> dict:
        return {"text": text, "items": [self.asset_item(a) for a in assets[:MAX_LINES]],
                "focus": [{"id": self.aid(a), "mark": self.tag(a), "level": a.get("level", "")} for a in assets],
                "remember": {"last_assets": [a["key"] for a in assets], **(extra or {})}}

    # ------------------------------------------------------------- resolving
    def rows(self, name: str, **args: Any) -> list[dict]:
        """A list tool's result, as a list. Some MCP servers send one content block per item and no
        structured result, so a list of one arrives as the item itself. Anything else (a notice, an
        error object, nothing) is not an empty list: the turn says the tool could not be read."""
        result = self.tool(name, **args)
        if isinstance(result, list):
            return result
        if isinstance(result, dict) and ("key" in result or "name" in result):
            return [result]
        self.step("mcp", "error", f"{name}: the result is not a list", type(result).__name__)
        raise ToolResultError(f"{name} returned {type(result).__name__}, not a list")

    def all_assets(self) -> list[dict]:
        return self.rows("list_tagged_assets_with_properties")

    def find_assets(self, p: BuildingParsed) -> list[dict] | dict:
        """The assets a question names. "it" after a list of several is asked about, not guessed."""
        everything = self.all_assets()
        if p.ids:
            found = []
            for name, wanted in p.ids:
                for a in everything:
                    actual = self.value(a, name)
                    if actual is not None and str(actual).upper() == wanted and a not in found:
                        found.append(a)
            if "same" in p.flags and len(found) > 1:
                pairs = "; ".join(f"{self.aid(a)} = {self.tag(a)}" for a in found)
                return {"text": self.say("ids_differ", pairs=pairs), "missed": True}
            return found
        last = self.session.get("last_assets") or []
        found = [a for a in everything if a["key"] in last]
        return self.ask_asset(found) if len(found) > 1 else found

    def with_missing(self, p: BuildingParsed, found: list[dict], text: str) -> str:
        """Two identifiers asked, one found: the answer says which one is not in the facility."""
        have = {str(self.value(a, name)).upper() for a in found for name, _ in p.ids}
        missing = [wanted for _, wanted in p.ids if wanted not in have]
        return text + ("\n" + self.say("ids_missing", ids=", ".join(missing)) if missing else "")

    def levels_with_assets(self) -> list[str]:
        assets = self.all_assets()
        return [level for level in self.pack.semantic.level_names if any(a.get("level") == level for a in assets)]

    def ask_level(self, p: BuildingParsed, options: list[str], why: str) -> dict:
        question = self.say("which_level")
        if why == "group":
            question = self.say("group_levels", alias=p.level_group["alias"], n=len(options))
        self.ask("level", question, options, keep=list(p.levels))
        if self.called:     # a handler-tool call is answered by calling again, with one of the levels or several
            return {"text": question + self.say("call_with_levels"), "options": options}
        return {"text": question + self.say("reply_one_or_all"), "options": options + [self.say("all_option")]}

    def ask_asset(self, assets: list[dict]) -> dict:
        question = self.say("which_asset", n=len(assets))
        ids = [self.aid(a) for a in assets]
        self.ask("asset", question, ids, names={fold(self.tag(a)): self.aid(a) for a in assets if self.tag(a)})
        asked = {"text": question + "\n" + self.asset_list(assets),
                 "items": [self.asset_item(a) for a in assets[:MAX_LINES]]}
        if self.called:     # a handler-tool call is answered by calling again with ids
            asked["text"] += "\n" + self.say("call_with_ids", field=self.fields["id"])
            asked["options"] = ids
        return asked

    # -------------------------------------------------------------- handlers
    def do_clarify_level(self, p: BuildingParsed) -> dict:
        return self.ask_level(p, self.levels_with_assets(), "missing")

    def do_asset_lookup(self, p: BuildingParsed) -> dict:
        found = self.find_assets(p)
        if isinstance(found, dict):
            return found
        if not found:
            return self.no_asset(p)
        text = self.say("found", n=len(found), noun=self.noun(p, len(found))) + "\n" + self.asset_list(found)
        return self.assets_result(found, self.with_missing(p, found, text))

    def do_asset_param(self, p: BuildingParsed) -> dict:
        found = self.find_assets(p)
        if isinstance(found, dict):
            return found
        if not found:
            return self.no_asset(p)
        label = self.label("parameters", p.param)
        lines = []
        for a in found:
            value = self.shown(p.param, self.value(a, p.param))
            lines.append(f'{self.aid(a)} {label}: {value if value not in (None, "") else "-"}')
        return self.assets_result(found, self.with_missing(p, found, "\n".join(lines)))

    def do_asset_location(self, p: BuildingParsed) -> dict:
        found = self.find_assets(p)
        if isinstance(found, dict):
            return found
        if not found:
            return self.no_asset(p)
        lines, named = [], []
        for a in found:
            rooms = a.get("rooms") or []
            if rooms:
                lines.append(self.say("located", id=self.aid(a), level=a.get("level"), rooms=", ".join(rooms)))
                named += [fold(r) for r in rooms if fold(r) not in named]
            else:
                lines.append(self.say("located_no_room", id=self.aid(a), level=a.get("level")))
        result = self.assets_result(found, self.with_missing(p, found, "\n".join(lines)))
        if named:
            # Every room the answer names is shown, not only the first asset's.
            by_name = {fold(r["name"]): r for r in self.rows("list_rooms")}
            matches = [by_name[name] for name in named if name in by_name]
            if matches:
                result["items"] += [{"kind": "room", "label": m["name"], "sub": m["level"]} for m in matches]
                result["remember"]["last_room"] = dict(matches[0])
                result["focus_rooms"] = matches
        return result

    def room_by_number(self, number: str) -> dict | None:
        return next((r for r in self.rows("list_rooms") if (r.get("number") or "").upper() == number), None)

    def do_room_contents(self, p: BuildingParsed) -> dict:
        room = self.room_by_number(p.room_ref)
        if room is None:
            return self.no_room(p)
        assets = self.rows("list_elements_in_room", room_name=room["name"])
        if p.klass:
            assets = [a for a in assets if self.is_class(a, p.klass)]
        remember = {"last_room": dict(room), "last_level": room["level"]}
        chip = {"kind": "room", "label": room["name"], "sub": room["level"]}
        if not assets:
            return {"text": self.say("room_empty", room=room["name"], level=room["level"]), "items": [chip],
                    "focus_rooms": [room], "remember": {**remember, "last_assets": []}}
        text = self.say("room_holds", room=room["name"], level=room["level"], n=len(assets),
                        noun=self.noun(p, len(assets))) + "\n" + self.asset_list(assets)
        result = self.assets_result(assets, text, remember)
        result["items"].insert(0, chip)
        result["focus_rooms"] = [room]
        return result

    def scope_levels(self, p: BuildingParsed) -> list[str] | dict:
        if p.level_unknown:
            known = ", ".join(level["name"] for level in self.rows("list_levels"))
            return {"text": self.say("no_such_level", level=p.level_unknown, known=known), "missed": True}
        if p.level_group:
            return self.ask_level(p, p.level_group["members"], "group")
        return p.levels

    def do_level_inventory(self, p: BuildingParsed) -> dict:
        levels = self.scope_levels(p)
        if isinstance(levels, dict):
            return levels
        assets = [a for level in levels for a in self.rows("list_assets_on_level", level_name=level)]
        if p.klass:
            assets = [a for a in assets if self.is_class(a, p.klass)]
        where = ", ".join(levels)
        noun = self.noun(p, len(assets))
        if not assets:
            return {"text": self.say("none_on_level", noun=noun, where=where),
                    "focus_levels": levels, "remember": {"last_assets": [], "last_level": where}}
        head = self.say("n_on_level", n=len(assets), noun=noun, where=where)
        result = self.assets_result(assets, head + "\n" + self.asset_list(assets), {"last_level": where})
        result["focus_levels"] = levels
        return result

    def do_level_rooms(self, p: BuildingParsed) -> dict:
        levels = self.scope_levels(p)
        if isinstance(levels, dict):
            return levels
        rooms = [r for level in levels for r in self.rows("list_rooms_on_level", level_name=level)]
        where = ", ".join(levels)
        if not rooms:
            return {"text": self.say("no_rooms_on", where=where)}
        lines = [f"- {r['name']}" for r in rooms[:MAX_LINES * 2]]
        if len(rooms) > MAX_LINES * 2:
            lines.append(self.say("more", n=len(rooms) - MAX_LINES * 2))
        return {"text": self.say("n_rooms_on", n=len(rooms), where=where) + "\n" + "\n".join(lines),
                "items": [{"kind": "room", "label": r["name"], "sub": r["level"]} for r in rooms[:MAX_LINES]],
                "focus_rooms": rooms, "focus_levels": levels, "remember": {"last_level": where}}

    def do_facility_inventory(self, p: BuildingParsed) -> dict:
        assets = self.all_assets()
        if p.klass:
            assets = [a for a in assets if self.is_class(a, p.klass)]
        by_level: dict[str, int] = {}
        for a in assets:
            by_level[a.get("level") or "?"] = by_level.get(a.get("level") or "?", 0) + 1
        order = {name: i for i, name in enumerate(self.pack.semantic.level_names)}
        summary = ", ".join(f"{level} {n}" for level, n in sorted(by_level.items(), key=lambda kv: order.get(kv[0], 99)))
        head = self.say("facility_total", n=len(assets), noun=self.noun(p, len(assets)), summary=summary)
        return self.assets_result(assets, head + "\n" + self.asset_list(assets))

    def room_on_level(self, p: BuildingParsed, room: dict, assets: list[dict], said: list[str]) -> list[dict]:
        """A level named next to a room says where the room is: room 401 is not on L5. It is the room's
        level that counts, not the unit's (a unit in a two-storey room hangs a level up)."""
        named = list(p.levels) + list((p.level_group or {}).get("members", []))
        said.append(self.say("scope_level", levels=", ".join(p.levels) or p.level_group["alias"]).strip())
        if "level_apart" in p.flags:        # "on L5 and in room 406": two conditions on the unit
            return [a for a in assets if a.get("level") in named]
        return assets if room["level"] in named else []

    def do_asset_filter(self, p: BuildingParsed) -> dict:
        last = self.session.get("last_assets")
        said: list[str] = []
        if "set" in p.flags and last is not None:
            # "them" is the starting set; a level or room named with it narrows it further.
            base = [a for a in self.all_assets() if a["key"] in last]
            where = self.say("scope_last", n=len(base))
            if p.room_ref:
                room = self.room_by_number(p.room_ref)
                if room is None:
                    return self.no_room(p)
                base = [a for a in base if any(fold(r) == fold(room["name"]) for r in a.get("rooms") or [])]
                said.append(self.say("scope_room", room=room["name"]).strip())
            if p.has_level and p.room_ref and not p.level_unknown:
                base = self.room_on_level(p, room, base, said)
            elif p.has_level:
                levels = self.scope_levels(p)
                if isinstance(levels, dict):
                    return levels
                base = [a for a in base if a.get("level") in levels]
                said.append(self.say("scope_level", levels=", ".join(levels)).strip())
        elif p.room_ref:
            room = self.room_by_number(p.room_ref)
            if room is None:
                return self.no_room(p)
            base = self.rows("list_elements_in_room", room_name=room["name"])
            where = self.say("scope_room", room=room["name"])
            if p.has_level:
                if p.level_unknown:
                    return self.scope_levels(p)
                base = self.room_on_level(p, room, base, said)
        elif p.has_level:
            levels = self.scope_levels(p)
            if isinstance(levels, dict):
                return levels
            base = [a for level in levels for a in self.rows("list_assets_on_level", level_name=level)]
            where = self.say("scope_level", levels=", ".join(levels))
        else:
            base = self.all_assets()
            where = self.say("scope_all")
        if p.klass:
            base = [a for a in base if self.is_class(a, p.klass)]

        kept = list(base)
        status_field, maker_field = self.fields["status"], self.fields["maker"]
        if p.status:
            value, negated = p.status
            kept = [a for a in kept if (fold(self.value(a, status_field)) == fold(value)) != negated]
            said.append(self.say("f_status_not" if negated else "f_status", value=self.label("status_values", value)))
        if p.threshold:
            name, op, number = p.threshold
            kept = [a for a in kept if _compare(self.value(a, name), op, number)]
            said.append(f"{self.label('parameters', name)} {op} {number}")
        if p.manufacturer:
            kept = [a for a in kept if fold(self.value(a, maker_field)) == fold(p.manufacturer)]
            said.append(self.say("f_maker", value=p.manufacturer))
        if p.sort:
            name, direction = p.sort
            kept.sort(key=lambda a: _num(self.value(a, name)), reverse=direction == "desc")
            kept.sort(key=lambda a: _num(self.value(a, name)) == float("inf"))   # no value: after all that have one
            narrowed = p.status or p.threshold or p.manufacturer
            limit = p.limit or (len(kept) if narrowed or "every" in p.flags else int(self.pack.semantic.vocab.get("default_rank_limit", 5)))
            # Never cut through a tie: everything that shares the last place is shown, and the answer says so.
            cut = _num(self.value(kept[limit - 1], name)) if 0 < limit <= len(kept) else None
            tied = [a for a in kept[limit:] if _num(self.value(a, name)) == cut]
            kept = kept[:limit] + tied
            rule = self.say("f_rank_low" if direction == "asc" else "f_rank_high",
                            field=self.label("parameters", name), n=limit)
            if tied:
                rule = self.say("ties", rule=rule, n=len([a for a in kept if _num(self.value(a, name)) == cut]))
            said.append(rule)
        if not said and not kept:
            return {"text": self.say("last_empty"), "remember": {"last_assets": []}}
        if not said:
            return self.assets_result(kept, self.say("all_of_them", n=len(kept), noun=self.noun(p, len(kept)))
                                      + "\n" + self.asset_list(kept))
        rule = "; ".join(said)
        if not kept:
            return {"text": self.say("none_match", where=where, rule=rule), "remember": {"last_assets": []}}
        return self.assets_result(kept, self.say("n_match", n=len(kept), where=where, rule=rule)
                                  + "\n" + self.asset_list(kept))

    def do_set_param(self, p: BuildingParsed) -> dict:
        last = self.session.get("last_assets") or []
        assets = [a for a in self.all_assets() if a["key"] in last]
        lines = [f"- {self.aid(a)}: {self.shown(p.param, self.value(a, p.param))}" for a in assets]
        return self.assets_result(assets, f"{self.label('parameters', p.param)}:\n" + "\n".join(lines))

    # ------------------------------------------------- what the turn asks for
    def answer_to(self, pending: dict[str, Any], norm: str) -> dict[str, Any] | None:
        """Read this message as the answer to the open question, or return None.

        It is an answer only if it IS one: an option (or, for levels, a level
        or "all"), with nothing but fillers around it. "not block 37", or a
        whole new question that happens to mention L4, is not.
        """
        options, langs, slot = pending["options"], self.pack.languages, pending.get("slot")
        chosen: list[str] = []
        if slot == "asset":
            named = (pending.get("names") or {}).get(fold(norm).replace(" ", ""))
            chosen = [named] if named else []
        else:
            text = f"level {norm}" if norm.isdigit() else norm       # "4" answers "which level?" with level 4
            cover = Cover(text)
            named, groups, other, group_item = [], [], False, None
            left = None
            for item in self.pack.semantic.find_levels(text, langs):
                cover.span(*item["span"])
                if item["kind"] == "name":
                    named.append(item["name"])
                elif item["kind"] == "group":
                    groups.append(set(item["members"]))
                    group_item = item
                else:
                    other = True
            if len(groups) == 1 and not named and not other and groups[0] < set(options) \
                    and not langs.unknown_words(cover.rest().replace("-", " ")):
                # "1" to "which level?": level 1 is several of the options. That is an answer, and a narrower
                # question, which is asked next. (When the options ARE the group, it answers nothing.)
                self.step("memory", "session", "answers the open question",
                          {"asked": pending["question"], "chose": f'{group_item["said"]} ({len(groups[0])} levels)'})
                return {"levels": list(pending.get("keep") or []), "level_group": {
                    "group": group_item["group"], "members": group_item["members"], "alias": group_item["said"]}}
            if len(named) > 1:          # "L2 to L5" is a range here too, not the two levels at its ends
                whole = parse(text, self.pack)
                named = whole.levels
                left = whole.unknown            # "block 35 or block 37": the "or" is read there
            chosen = [name for name in dict.fromkeys(named) if name in options]
            # "L1 block 37": the group only says where block 37 is. A group on its own is the very thing
            # that was ambiguous, and a level that is not an option is something else being asked.
            if other or len(chosen) != len(set(named)) or any(not (group & set(chosen)) for group in groups) \
                    or (langs.unknown_words(cover.rest().replace("-", " ")) if left is None else left):
                chosen = []
        if not chosen:
            everything = langs.phrases("all_replies") + (langs.phrases("both_replies") if len(options) == 2 else [])
            reply = option_reply(norm, options, everything)
            if reply == "*" and slot != "asset":
                chosen = list(options)
            elif reply and reply != "*":
                chosen = [reply]
        if not chosen:
            return None
        self.step("memory", "session", "answers the open question",
                  {"asked": pending["question"], "chose": chosen if len(chosen) <= 4 else f"{len(chosen)} options"})
        if slot == "asset":
            return {"ids": [(self.fields["id"], chosen[0])]}
        return {"levels": list(dict.fromkeys(list(pending.get("keep") or []) + chosen))}

    def trace_references(self, p: BuildingParsed, intent: str) -> None:
        last = self.session.get("last_assets") or []
        if intent in ("asset_lookup", "asset_param", "asset_location") and not p.ids and last:
            self.step("memory", "session", f'"it" -> the last answer ({len(last)} asset{"s" * (len(last) != 1)})')
        if intent in ("asset_filter", "set_param") and "set" in p.flags and last:
            self.step("memory", "session", f'"them" -> the {len(last)} assets from the last answer')

    def viewer_action(self, focus: list | None = None, focus_rooms: list | None = None,
                      focus_levels: list | None = None) -> dict | None:
        """Isolate and fit what the answer is about: assets, rooms, levels."""
        if not (focus or focus_rooms or focus_levels):
            return None
        viewer = {"type": "search-focus", "isolate": True, "zoomMode": "fit", "assets": focus or [],
                  "rooms": [{"number": r.get("number", ""), "name": r.get("name", ""), "level": r.get("level", "")}
                            for r in (focus_rooms or [])],
                  "levels": focus_levels or []}
        parts = [f"{len(focus)} asset{'s' * (len(focus) != 1)}" if focus else "",
                 f"{len(focus_rooms)} room{'s' * (len(focus_rooms) != 1)}" if focus_rooms else "",
                 f"level {', '.join(focus_levels)}" if focus_levels else ""]
        self.step("answer", "viewer", "viewer action: isolate and fit " + ", ".join(x for x in parts if x))
        return viewer

    # --------------------------------------------------------------- misc
    # "missed": what was asked about does not exist. Nothing was answered, so the list an earlier answer
    # gave stays what "them" and "it" point at.
    def no_asset(self, p: BuildingParsed) -> dict:
        asked = ", ".join(v for _, v in p.ids) or self.say("asset_you_mean")
        return {"text": self.say("no_asset", asked=asked), "missed": True}

    def no_room(self, p: BuildingParsed) -> dict:
        return {"text": self.say("no_such_room", room=p.room_ref), "missed": True}

    def is_class(self, asset: dict, klass: str) -> bool:
        return fold(asset.get("name")) == fold(klass) or fold(asset.get("classification")) == fold(klass)


def _num(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float("inf")


def _compare(value: Any, op: str, number: float) -> bool:
    v = _num(value)
    if v == float("inf"):
        return False
    return {"<": v < number, "<=": v <= number, ">": v > number, ">=": v >= number}[op]
