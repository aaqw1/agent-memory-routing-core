"""Handlers: one method per intent. Each answers only through tool calls.

``Handlers`` is mixed into the turn object, which supplies ``tool()``,
``say()``, ``label()``, ``step()``, ``session`` and ``pack``.
"""
from __future__ import annotations

from typing import Any

from ..text import fold
from .rules import Parsed

MAX_LINES = 12


class Handlers:
    # ------------------------------------------------------------ formatting
    def asset_item(self, a: dict) -> dict:
        props = a.get("properties") or {}
        return {"kind": "asset", "key": a["key"], "id": str(props.get("Maximo ID") or ""),
                "label": f'{props.get("Maximo ID", "")} {(a.get("source") or {}).get("Mark", "")}'.strip(),
                "sub": f'{a.get("level", "")} | {", ".join(a.get("rooms") or []) or self.say("no room", "无房间")}',
                "status": props.get("StatusDescription", "")}

    def asset_line(self, a: dict) -> str:
        props = a.get("properties") or {}
        room = ", ".join(a.get("rooms") or []) or self.say("(no room)", "(无房间)")
        status = self.label("status_values", str(props.get("StatusDescription", "")))
        return self.say(
            f'- {props.get("Maximo ID")} {(a.get("source") or {}).get("Mark", "")} | {a.get("level")} | {room} | '
            f'{status} | {props.get("RemainLife")} yrs left | health {props.get("HealthScore")}',
            f'- {props.get("Maximo ID")} {(a.get("source") or {}).get("Mark", "")} | {a.get("level")} | {room} | '
            f'{status} | 剩余 {props.get("RemainLife")} 年 | 健康 {props.get("HealthScore")}')

    def asset_list(self, assets: list[dict]) -> str:
        lines = [self.asset_line(a) for a in assets[:MAX_LINES]]
        if len(assets) > MAX_LINES:
            lines.append(self.say(f"... and {len(assets) - MAX_LINES} more", f"... 另外还有 {len(assets) - MAX_LINES} 个"))
        return "\n".join(lines)

    def class_noun(self, p: Parsed, n: int) -> str:
        if p.klass:
            return self.label("asset_classes", p.klass[0]) if self.lang == "zh" or n == 1 else \
                self.label("asset_classes", p.klass[0]) + "s"
        return self.say("asset" if n == 1 else "assets", "设备")

    def assets_result(self, assets: list[dict], text: str, extra: dict | None = None) -> dict:
        return {"text": text, "items": [self.asset_item(a) for a in assets[:MAX_LINES]],
                "focus": [{"id": str((a.get("properties") or {}).get("Maximo ID")),
                           "mark": (a.get("source") or {}).get("Mark", ""), "level": a.get("level", "")}
                          for a in assets],
                "remember": {"last_assets": [a["key"] for a in assets], **(extra or {})}}

    # ------------------------------------------------------------- resolving
    def all_assets(self) -> list[dict]:
        return self.tool("list_tagged_assets_with_properties")

    def find_assets(self, p: Parsed) -> list[dict]:
        everything = self.all_assets()
        found = []
        for field, value in p.ids:
            for a in everything:
                actual = (a.get("properties") or {}).get(field, (a.get("source") or {}).get(field))
                if actual is not None and str(actual).upper() == value and a not in found:
                    found.append(a)
        if not p.ids:
            keys = (self.session.get("last_assets") or [])[:1]
            found = [a for a in everything if a["key"] in keys]
        return found

    def levels_with_assets(self) -> list[str]:
        assets = self.all_assets()
        order = [level for level in self.pack.semantic.level_names if any(a.get("level") == level for a in assets)]
        return order

    def ask_level(self, p: Parsed, options: list[str], why: str) -> dict:
        question = self.say("Which level?", "哪一层?")
        if why == "group":
            question = self.say(f'"{p.level_group["alias"]}" covers {len(options)} levels. Which one?',
                                f'"{p.level_group["alias"]}" 包含 {len(options)} 个楼层, 要哪一个?')
        self.session["pending"] = {"question": question, "options": options, "text": self.text}
        self.step("memory", "session", "asked a clarifying question and kept it open for the next turn",
                  {"options": options})
        return {"text": question + self.say(' Reply with one, or "all".', ' 回复其中一个, 或 "全部"。'),
                "options": options + [self.say("all", "全部")]}

    # -------------------------------------------------------------- handlers
    def do_clarify_level(self, p: Parsed) -> dict:
        return self.ask_level(p, self.levels_with_assets(), "missing")

    def do_help(self, p: Parsed) -> dict:
        lines = [f"- {name}: {pb['rules'][0] if pb['rules'] else ''}" for name, pb in self.pack.skill.playbooks.items()
                 if name not in ("help",)]
        return {"text": self.say("I answer from this facility's data only. Things I can do:\n",
                                 "我只根据这个设施的数据回答。我能做的:\n") + "\n".join(lines)}

    def do_known_gap(self, p: Parsed) -> dict:
        return {"text": p.gap.get(self.lang) or p.gap.get("en", "")}

    def do_asset_lookup(self, p: Parsed) -> dict:
        found = self.find_assets(p)
        if not found:
            return self.no_asset(p)
        text = self.say(f"Found {len(found)} asset{'s' if len(found) > 1 else ''}:\n",
                        f"找到 {len(found)} 个设备:\n") + self.asset_list(found)
        return self.assets_result(found, text)

    def do_asset_param(self, p: Parsed) -> dict:
        found = self.find_assets(p)
        if not found:
            return self.no_asset(p)
        field = p.param[0]
        label = self.label("parameters", field)
        lines = []
        for a in found:
            value = (a.get("properties") or {}).get(field, (a.get("source") or {}).get(field))
            if field == "StatusDescription":
                value = self.label("status_values", str(value))
            lines.append(f'{(a.get("properties") or {}).get("Maximo ID")} {label}: {value if value not in (None, "") else "-"}')
        return self.assets_result(found, "\n".join(lines))

    def do_asset_location(self, p: Parsed) -> dict:
        found = self.find_assets(p)
        if not found:
            return self.no_asset(p)
        lines, room = [], None
        for a in found:
            maximo = (a.get("properties") or {}).get("Maximo ID")
            rooms = a.get("rooms") or []
            if rooms:
                lines.append(self.say(f"{maximo} is on {a.get('level')}, in {', '.join(rooms)}.",
                                      f"{maximo} 在 {a.get('level')}, 房间 {', '.join(rooms)}。"))
                room = room or rooms[0]
            else:
                lines.append(self.say(
                    f"{maximo} is on {a.get('level')}. The model does not bind it to a room.",
                    f"{maximo} 在 {a.get('level')}。模型里没有把它关联到房间。"))
        result = self.assets_result(found, "\n".join(lines))
        if room:
            match = next((r for r in self.tool("list_rooms") if fold(r["name"]) == fold(room)), None)
            if match:
                result["items"].append({"kind": "room", "label": match["name"], "sub": match["level"]})
                result["remember"]["last_room"] = match
                result["focus_rooms"] = [match]
        return result

    def do_room_contents(self, p: Parsed) -> dict:
        room = next((r for r in self.tool("list_rooms") if (r.get("number") or "").upper() == p.room_ref), None)
        if room is None:
            return {"text": self.say(f"There is no room {p.room_ref} in this facility.",
                                     f"这个设施里没有 {p.room_ref} 房间。")}
        assets = self.tool("list_elements_in_room", room_name=room["name"])
        remember = {"last_room": room, "last_level": room["level"]}
        if not assets:
            return {"text": self.say(f"{room['name']} ({room['level']}) holds no tagged assets in this snapshot.",
                                     f"{room['name']} ({room['level']}) 在这份快照里没有已标记的设备。"),
                    "items": [{"kind": "room", "label": room["name"], "sub": room["level"]}],
                    "focus_rooms": [room], "remember": {**remember, "last_assets": []}}
        text = self.say(f"{room['name']} ({room['level']}) holds {len(assets)} tagged asset{'s' if len(assets) > 1 else ''}:\n",
                        f"{room['name']} ({room['level']}) 里有 {len(assets)} 个已标记设备:\n") + self.asset_list(assets)
        result = self.assets_result(assets, text, remember)
        result["items"].insert(0, {"kind": "room", "label": room["name"], "sub": room["level"]})
        result["focus_rooms"] = [room]
        return result

    def scope_levels(self, p: Parsed) -> list[str] | dict:
        if p.level_unknown:
            known = ", ".join(level["name"] for level in self.tool("list_levels"))
            return {"text": self.say(f"This facility has no level {p.level_unknown}. Its levels: {known}.",
                                     f"这个设施没有 {p.level_unknown} 层。现有楼层: {known}。")}
        if p.level_group:
            return self.ask_level(p, p.level_group["members"], "group")
        return p.levels

    def do_level_inventory(self, p: Parsed) -> dict:
        levels = self.scope_levels(p)
        if isinstance(levels, dict):
            return levels
        assets = [a for level in levels for a in self.tool("list_assets_on_level", level_name=level)]
        if p.klass:
            assets = [a for a in assets if self.is_class(a, p.klass[0])]
        where = ", ".join(levels)
        noun = self.class_noun(p, len(assets))
        if not assets:
            return {"text": self.say(f"No {noun} on {where}.", f"{where} 没有{noun}。"),
                    "focus_levels": levels, "remember": {"last_assets": [], "last_level": where}}
        head = self.say(f"{len(assets)} {noun} on {where}:\n", f"{where} 有 {len(assets)} 个{noun}:\n")
        result = self.assets_result(assets, head + self.asset_list(assets), {"last_level": where})
        result["focus_levels"] = levels
        return result

    def do_level_rooms(self, p: Parsed) -> dict:
        levels = self.scope_levels(p)
        if isinstance(levels, dict):
            return levels
        rooms = [r for level in levels for r in self.tool("list_rooms_on_level", level_name=level)]
        where = ", ".join(levels)
        if not rooms:
            return {"text": self.say(f"No rooms on {where}.", f"{where} 没有房间。")}
        lines = [f"- {r['name']}" for r in rooms[:MAX_LINES * 2]]
        return {"text": self.say(f"{len(rooms)} rooms on {where}:\n", f"{where} 有 {len(rooms)} 个房间:\n") + "\n".join(lines),
                "items": [{"kind": "room", "label": r["name"], "sub": r["level"]} for r in rooms[:MAX_LINES]],
                "focus_rooms": rooms, "focus_levels": levels, "remember": {"last_level": where}}

    def do_facility_inventory(self, p: Parsed) -> dict:
        assets = self.all_assets()
        if p.klass:
            assets = [a for a in assets if self.is_class(a, p.klass[0])]
        noun = self.class_noun(p, len(assets))
        by_level: dict[str, int] = {}
        for a in assets:
            by_level[a.get("level") or "?"] = by_level.get(a.get("level") or "?", 0) + 1
        order = {name: i for i, name in enumerate(self.pack.semantic.level_names)}
        summary = ", ".join(f"{level} {n}" for level, n in sorted(by_level.items(), key=lambda kv: order.get(kv[0], 99)))
        head = self.say(f"The whole facility has {len(assets)} {noun}. By level: {summary}.\n",
                        f"整个设施共有 {len(assets)} 个{noun}。按楼层: {summary}。\n")
        return self.assets_result(assets, head + self.asset_list(assets))

    def do_asset_filter(self, p: Parsed) -> dict:
        last = self.session.get("last_assets") or []
        if "set" in p.flags and last:
            base = [a for a in self.all_assets() if a["key"] in last]
            where = self.say(f"of the {len(base)} from the last answer", f"上一轮的 {len(base)} 个里")
        elif p.room_ref:
            room = next((r for r in self.tool("list_rooms") if (r.get("number") or "").upper() == p.room_ref), None)
            if room is None:
                return {"text": self.say(f"There is no room {p.room_ref}.", f"没有 {p.room_ref} 房间。")}
            base = self.tool("list_elements_in_room", room_name=room["name"])
            where = self.say(f"in {room['name']}", f"{room['name']} 里")
        elif p.levels or p.level_group or p.level_unknown:
            levels = self.scope_levels(p)
            if isinstance(levels, dict):
                return levels
            base = [a for level in levels for a in self.tool("list_assets_on_level", level_name=level)]
            where = self.say(f"on {', '.join(levels)}", f"{', '.join(levels)} 上")
        else:
            base = self.all_assets()
            where = self.say("in the whole facility", "整个设施里")
        if p.klass:
            base = [a for a in base if self.is_class(a, p.klass[0])]

        kept, said = list(base), []
        if p.status:
            value, _, negated = p.status
            kept = [a for a in kept if (str((a.get("properties") or {}).get("StatusDescription")) == value) != negated]
            said.append(self.say(f"status {'not ' if negated else ''}{self.label('status_values', value)}",
                                 f"状态{'不是' if negated else '为'} {self.label('status_values', value)}"))
        if p.threshold:
            field, op, number = p.threshold
            kept = [a for a in kept if _compare((a.get("properties") or {}).get(field), op, number)]
            said.append(f"{self.label('parameters', field)} {op} {number}")
        if p.manufacturer:
            kept = [a for a in kept if fold((a.get("properties") or {}).get("Manufacturer")) == fold(p.manufacturer[0])]
            said.append(self.say(f"made by {p.manufacturer[0]}", f"厂家 {p.manufacturer[0]}"))
        if p.sort:
            field, direction = p.sort
            kept.sort(key=lambda a: _num((a.get("properties") or {}).get(field)), reverse=direction == "desc")
            limit = p.limit or (5 if not (p.status or p.threshold or p.manufacturer) else len(kept))
            kept = kept[:limit]
            said.append(self.say(f"{'lowest' if direction == 'asc' else 'highest'} {self.label('parameters', field)}, top {limit}",
                                 f"{self.label('parameters', field)}{'最低' if direction == 'asc' else '最高'}的前 {limit} 个"))
        if not said:
            noun = self.class_noun(p, len(kept))
            return self.assets_result(kept, self.say(f"All {len(kept)} of them are tagged {noun}:\n",
                                                     f"这 {len(kept)} 个都是已标记设备:\n") + self.asset_list(kept))
        rule = "; ".join(said)
        if not kept:
            return {"text": self.say(f"None {where} match ({rule}).", f"{where}没有符合条件的设备 ({rule})。"),
                    "remember": {"last_assets": []}}
        head = self.say(f"{len(kept)} {where} match ({rule}):\n", f"{where}有 {len(kept)} 个符合 ({rule}):\n")
        return self.assets_result(kept, head + self.asset_list(kept))

    def do_set_param(self, p: Parsed) -> dict:
        last = self.session.get("last_assets") or []
        assets = [a for a in self.all_assets() if a["key"] in last]
        field = p.param[0]
        label = self.label("parameters", field)
        lines = []
        for a in assets:
            value = (a.get("properties") or {}).get(field, (a.get("source") or {}).get(field))
            if field == "StatusDescription":
                value = self.label("status_values", str(value))
            lines.append(f'- {(a.get("properties") or {}).get("Maximo ID")}: {value}')
        return self.assets_result(assets, f"{label}:\n" + "\n".join(lines))

    def do_fallback(self, p: Parsed) -> dict:
        examples = self.pack.meta.get("examples", {}).get(self.lang) or self.pack.meta.get("examples", {}).get("en", [])
        return {"text": self.say("I can't answer that from this facility's data, and I won't guess. Try for example:\n",
                                 "这个问题我无法根据该设施的数据回答, 也不会猜。可以试试:\n")
                + "\n".join(f"- {e}" for e in examples[:4])}

    # --------------------------------------------------------------- misc
    def no_asset(self, p: Parsed) -> dict:
        asked = ", ".join(v for _, v in p.ids) or self.say("the asset you mean", "你说的设备")
        return {"text": self.say(f"No asset matches {asked} in this facility.", f"这个设施里没有 {asked} 这个设备。")}

    def is_class(self, asset: dict, klass: str) -> bool:
        return fold(asset.get("name")) == fold(klass) or fold(asset.get("classification")) == fold(klass)


def _num(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float("inf")


def _compare(value: Any, op: str, number: float) -> bool:
    v = _num(value)
    return v != float("inf") and (v <= number if op == "<=" else v >= number)
