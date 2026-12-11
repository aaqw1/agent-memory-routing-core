"""Handlers: one method per intent. Each answers only through tool calls.

``Handlers`` is mixed into the turn object, which supplies ``tool()``,
``say()``, ``label()``, ``step()``, ``session`` and ``pack``.

Nothing here names a property of a particular data source: which field is the
identifier, the tag, the status or the maker comes from ``pack.json``
(``fields``), and every sentence comes from ``locale/``.
"""
from __future__ import annotations

from typing import Any

from ..text import fold
from .rules import Parsed

MAX_LINES = 12
DEFAULT_FIELDS = {"id": "id", "tag": "name", "status": "status", "maker": "manufacturer", "summary": []}


class CoreHandlers:
    """The answers every domain needs. A domain's handlers build on this class."""

    def do_help(self, p: Parsed) -> dict:
        lines = [f"- {name}: {pb['rules'][0] if pb['rules'] else ''}" for name, pb in self.pack.skill.playbooks.items()
                 if name not in ("help",)]
        return {"text": self.say("help_head") + "\n" + "\n".join(lines)}

    def do_known_gap(self, p: Parsed) -> dict:
        return {"text": p.gap.get(self.lang) or p.gap.get("en", "")}

    def do_fallback(self, p: Parsed) -> dict:
        """Say what stopped the answer: words not understood, words that could not be used, or nothing to go on."""
        quoted = lambda words: ", ".join(f'"{w}"' for w in words)
        if p.blocked == "unknown":
            return {"text": self.say("not_understood", words=quoted(p.unknown))}
        if p.blocked == "unused":
            return {"text": self.say("cannot_combine", words=quoted(p.unused))}
        if p.blocked == "referent":
            return {"text": self.say("no_referent", words=quoted(p.unused))}
        examples = self.pack.meta.get("examples", {}).get(self.lang) or self.pack.meta.get("examples", {}).get("en", [])
        lines = [self.say("cant_answer")]
        if p.unknown:
            lines.append(self.say("unknown_words", words=quoted(p.unknown)))
        return {"text": "\n".join(lines + [self.say("try_examples")] + [f"- {e}" for e in examples[:4]])}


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
        """A raw value as the user reads it: status values use the vocabulary's label."""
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

    def noun(self, p: Parsed, n: int) -> str:
        if p.klass:
            return self.label("asset_classes", p.klass) + ("" if n == 1 else self.pack.languages.plural(self.lang))
        return self.say("asset_one" if n == 1 else "asset_many")

    def assets_result(self, assets: list[dict], text: str, extra: dict | None = None) -> dict:
        return {"text": text, "items": [self.asset_item(a) for a in assets[:MAX_LINES]],
                "focus": [{"id": self.aid(a), "mark": self.tag(a), "level": a.get("level", "")} for a in assets],
                "remember": {"last_assets": [a["key"] for a in assets], **(extra or {})}}

    # ------------------------------------------------------------- resolving
    def all_assets(self) -> list[dict]:
        return self.tool("list_tagged_assets_with_properties")

    def find_assets(self, p: Parsed) -> list[dict] | dict:
        """The assets a question names. "it" after a list of several is asked about, not guessed."""
        everything = self.all_assets()
        if p.ids:
            found = []
            for name, wanted in p.ids:
                for a in everything:
                    actual = self.value(a, name)
                    if actual is not None and str(actual).upper() == wanted and a not in found:
                        found.append(a)
            return found
        last = self.session.get("last_assets") or []
        found = [a for a in everything if a["key"] in last]
        return self.ask_asset(found) if len(found) > 1 else found

    def with_missing(self, p: Parsed, found: list[dict], text: str) -> str:
        """Two identifiers asked, one found: the answer says which one is not in the facility."""
        have = {str(self.value(a, name)).upper() for a in found for name, _ in p.ids}
        missing = [wanted for _, wanted in p.ids if wanted not in have]
        return text + ("\n" + self.say("ids_missing", ids=", ".join(missing)) if missing else "")

    def levels_with_assets(self) -> list[str]:
        assets = self.all_assets()
        return [level for level in self.pack.semantic.level_names if any(a.get("level") == level for a in assets)]

    def ask(self, slot: str, question: str, options: list[str], **more: Any) -> None:
        self.session["pending"] = {"slot": slot, "question": question, "options": options, "text": self.text,
                                   "norm": self.reading.norm, "lang": self.lang, **more}
        self.step("memory", "session", "asked a clarifying question and kept it open for the next turn",
                  {"options": options if len(options) <= 12 else f"{len(options)} options"})

    def ask_level(self, p: Parsed, options: list[str], why: str) -> dict:
        question = self.say("which_level")
        if why == "group":
            question = self.say("group_levels", alias=p.level_group["alias"], n=len(options))
        self.ask("level", question, options, keep=list(p.levels))
        return {"text": question + self.say("reply_one_or_all"), "options": options + [self.say("all_option")]}

    def ask_asset(self, assets: list[dict]) -> dict:
        question = self.say("which_asset", n=len(assets))
        self.ask("asset", question, [self.aid(a) for a in assets],
                 names={fold(self.tag(a)): self.aid(a) for a in assets if self.tag(a)})
        return {"text": question + "\n" + self.asset_list(assets),
                "items": [self.asset_item(a) for a in assets[:MAX_LINES]]}

    # -------------------------------------------------------------- handlers
    def do_clarify_level(self, p: Parsed) -> dict:
        return self.ask_level(p, self.levels_with_assets(), "missing")

    def do_asset_lookup(self, p: Parsed) -> dict:
        found = self.find_assets(p)
        if isinstance(found, dict):
            return found
        if not found:
            return self.no_asset(p)
        text = self.say("found", n=len(found), noun=self.noun(p, len(found))) + "\n" + self.asset_list(found)
        return self.assets_result(found, self.with_missing(p, found, text))

    def do_asset_param(self, p: Parsed) -> dict:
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

    def do_asset_location(self, p: Parsed) -> dict:
        found = self.find_assets(p)
        if isinstance(found, dict):
            return found
        if not found:
            return self.no_asset(p)
        lines, room = [], None
        for a in found:
            rooms = a.get("rooms") or []
            if rooms:
                lines.append(self.say("located", id=self.aid(a), level=a.get("level"), rooms=", ".join(rooms)))
                room = room or rooms[0]
            else:
                lines.append(self.say("located_no_room", id=self.aid(a), level=a.get("level")))
        result = self.assets_result(found, self.with_missing(p, found, "\n".join(lines)))
        if room:
            match = next((r for r in self.tool("list_rooms") if fold(r["name"]) == fold(room)), None)
            if match:
                result["items"].append({"kind": "room", "label": match["name"], "sub": match["level"]})
                result["remember"]["last_room"] = dict(match)
                result["focus_rooms"] = [match]
        return result

    def room_by_number(self, number: str) -> dict | None:
        return next((r for r in self.tool("list_rooms") if (r.get("number") or "").upper() == number), None)

    def do_room_contents(self, p: Parsed) -> dict:
        room = self.room_by_number(p.room_ref)
        if room is None:
            return {"text": self.say("no_such_room", room=p.room_ref)}
        assets = self.tool("list_elements_in_room", room_name=room["name"])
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

    def scope_levels(self, p: Parsed) -> list[str] | dict:
        if p.level_unknown:
            known = ", ".join(level["name"] for level in self.tool("list_levels"))
            return {"text": self.say("no_such_level", level=p.level_unknown, known=known)}
        if p.level_group:
            return self.ask_level(p, p.level_group["members"], "group")
        return p.levels

    def do_level_inventory(self, p: Parsed) -> dict:
        levels = self.scope_levels(p)
        if isinstance(levels, dict):
            return levels
        assets = [a for level in levels for a in self.tool("list_assets_on_level", level_name=level)]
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

    def do_level_rooms(self, p: Parsed) -> dict:
        levels = self.scope_levels(p)
        if isinstance(levels, dict):
            return levels
        rooms = [r for level in levels for r in self.tool("list_rooms_on_level", level_name=level)]
        where = ", ".join(levels)
        if not rooms:
            return {"text": self.say("no_rooms_on", where=where)}
        lines = [f"- {r['name']}" for r in rooms[:MAX_LINES * 2]]
        return {"text": self.say("n_rooms_on", n=len(rooms), where=where) + "\n" + "\n".join(lines),
                "items": [{"kind": "room", "label": r["name"], "sub": r["level"]} for r in rooms[:MAX_LINES]],
                "focus_rooms": rooms, "focus_levels": levels, "remember": {"last_level": where}}

    def do_facility_inventory(self, p: Parsed) -> dict:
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

    def do_asset_filter(self, p: Parsed) -> dict:
        last = self.session.get("last_assets")
        said: list[str] = []
        if "set" in p.flags and last is not None:
            # "them" is the starting set; a level or room named with it narrows it further.
            base = [a for a in self.all_assets() if a["key"] in last]
            where = self.say("scope_last", n=len(base))
            if p.room_ref:
                room = self.room_by_number(p.room_ref)
                if room is None:
                    return {"text": self.say("no_such_room", room=p.room_ref)}
                base = [a for a in base if any(fold(r) == fold(room["name"]) for r in a.get("rooms") or [])]
                said.append(self.say("scope_room", room=room["name"]).strip())
            if p.has_level:
                levels = self.scope_levels(p)
                if isinstance(levels, dict):
                    return levels
                base = [a for a in base if a.get("level") in levels]
                said.append(self.say("scope_level", levels=", ".join(levels)).strip())
        elif p.room_ref:
            room = self.room_by_number(p.room_ref)
            if room is None:
                return {"text": self.say("no_such_room", room=p.room_ref)}
            base = self.tool("list_elements_in_room", room_name=room["name"])
            where = self.say("scope_room", room=room["name"])
        elif p.has_level:
            levels = self.scope_levels(p)
            if isinstance(levels, dict):
                return levels
            base = [a for level in levels for a in self.tool("list_assets_on_level", level_name=level)]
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
            kept = [a for a in kept if (str(self.value(a, status_field)) == value) != negated]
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
            narrowed = p.status or p.threshold or p.manufacturer
            limit = p.limit or (len(kept) if narrowed else int(self.pack.semantic.vocab.get("default_rank_limit", 5)))
            # Never cut through a tie: everything that shares the last place is shown, and the answer says so.
            cut = _num(self.value(kept[limit - 1], name)) if 0 < limit <= len(kept) else None
            tied = [a for a in kept[limit:] if _num(self.value(a, name)) == cut]
            kept = kept[:limit] + tied
            rule = self.say("f_rank_low" if direction == "asc" else "f_rank_high",
                            field=self.label("parameters", name), n=limit)
            if tied:
                rule = self.say("ties", rule=rule, n=len([a for a in kept if _num(self.value(a, name)) == cut]))
            said.append(rule)
        if not said:
            return self.assets_result(kept, self.say("all_of_them", n=len(kept), noun=self.noun(p, len(kept)))
                                      + "\n" + self.asset_list(kept))
        rule = "; ".join(said)
        if not kept:
            return {"text": self.say("none_match", where=where, rule=rule), "remember": {"last_assets": []}}
        return self.assets_result(kept, self.say("n_match", n=len(kept), where=where, rule=rule)
                                  + "\n" + self.asset_list(kept))

    def do_set_param(self, p: Parsed) -> dict:
        last = self.session.get("last_assets") or []
        assets = [a for a in self.all_assets() if a["key"] in last]
        lines = [f"- {self.aid(a)}: {self.shown(p.param, self.value(a, p.param))}" for a in assets]
        return self.assets_result(assets, f"{self.label('parameters', p.param)}:\n" + "\n".join(lines))

    # --------------------------------------------------------------- misc
    def no_asset(self, p: Parsed) -> dict:
        asked = ", ".join(v for _, v in p.ids) or self.say("asset_you_mean")
        return {"text": self.say("no_asset", asked=asked)}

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
