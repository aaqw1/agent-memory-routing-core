"""AEC: buildings. Levels, rooms and tagged equipment, read from a twin or a model through MCP tools.

- ``reader.py``         how a building question is read (levels, rooms, classes, status, makers), which
                        handler it goes to, and the slots each handler uses
- ``semantic.py``       the glossary lookups for buildings: level names, level aliases and groups
- ``locale/``           the building words ("which floor", room and level patterns) and the replies of
                        these handlers, one file per language, added to ``agent_core/locale``
- ``handlers.py``       one handler per kind of question, the reading of an answer to "which level?" or
                        "which one?", and the viewer action (isolate and fit assets, rooms, levels)
- ``handler_tools.py``  the same handlers as three tools, called with arguments instead of words
- ``snapshot.py``       the data tools, with the live server's names, over a pack's ``facility.json``
- this file             what a conversation remembers, what Eval may teach, and how the LLM and the
                        golden set speak of buildings
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from agent_core.domain import Domain
from . import handler_tools
from . import reader as rules
from .handlers import Handlers
from .semantic import ALIAS_SECTIONS, LEVEL_ALIASES, WORD_SECTIONS, BuildingGlossary
from .snapshot import TandemSnapshot


class AecDomain(Domain):
    name = "aec"
    handlers = Handlers
    referent = "last_assets"
    clarifies = frozenset({"clarify_level"})
    alias_sections = ALIAS_SECTIONS
    word_sections = WORD_SECTIONS
    reader = rules.BuildingReader
    uses = rules.USES
    locale = Path(__file__).resolve().parent / "locale"
    locale_word_keys = ("level_suffixes",)
    locale_pattern_keys = ("level_patterns", "room_patterns")

    # ---------------------------------------------------------------- reading
    def pick(self, parsed, session: dict[str, Any]) -> tuple[str, str]:
        return rules.pick(parsed, session)

    def refer_back(self, parsed, session: dict[str, Any], ones: str, which: str, there: str) -> None:
        rules.refer_back(parsed, session, ones, which, there)

    # ---------------------------------------------------------------- session
    def new_session(self) -> dict[str, Any]:
        session = super().new_session()
        pending = session.pop("pending")
        return {
            **session,
            "last_assets": None,    # asset keys the last answer listed ([] = it listed none; None = it was not a list)
            "last_room": None,      # {"name", "number", "level"}
            "last_level": None,     # level name
            "pending": pending,     # stays the last key, where it has always been
        }

    def apply_answer(self, parsed, answer: dict[str, Any]) -> None:
        """``answer`` is {"levels": [...]} (which level was meant), with ``level_group`` when the reply named
        several levels at once, or {"ids": [...]} (which asset)."""
        if answer.get("levels") is not None:
            parsed.levels, parsed.level_group, parsed.level_unknown = list(answer["levels"]), None, None
            parsed.flags.discard("levels")      # "assets on a level": now it is said which one
            if answer["levels"] or not answer.get("level_group"):
                parsed.hits.append({"kind": "level", "said": "(your choice)", "means": ", ".join(answer["levels"])})
        if answer.get("level_group"):
            parsed.level_group = dict(answer["level_group"])
            parsed.hits.append({"kind": "level group", "said": "(your choice)",
                                "means": f'{parsed.level_group["group"]} = {", ".join(parsed.level_group["members"])}'})
        if answer.get("ids"):
            parsed.ids = [tuple(pair) for pair in answer["ids"]]
            parsed.hits.append({"kind": "identifier", "said": "(your choice)",
                                "means": ", ".join(f"{name} {value}" for name, value in parsed.ids)})

    # ----------------------------------------------------------------- memory
    def semantic(self, glossary: dict[str, Any], meta: dict[str, Any], facility: dict[str, Any] | None) -> BuildingGlossary:
        return BuildingGlossary.load(glossary, meta, facility)

    def describe(self, pack) -> dict[str, Any]:
        return {"levels": len(pack.semantic.level_names)}

    # ------------------------------------------------------------- data tools
    def snapshot_tools(self, facility: dict[str, Any]) -> TandemSnapshot:
        return TandemSnapshot(facility)

    # ---------------------------------------------------------- handler tools
    def handler_tools(self, pack) -> list[dict[str, Any]]:
        return handler_tools.tools(pack)

    def handler_call(self, reading, intent: str, session: dict[str, Any], lang: str) -> dict[str, Any] | None:
        return handler_tools.call_from_reading(reading, intent, session, lang)

    def reading_from_args(self, pack, tool: str, args: dict[str, Any]):
        return handler_tools.reading_from_args(pack, tool, args)

    def handler_output(self, result: dict[str, Any]) -> dict[str, Any]:
        return handler_tools.output(result)

    def plan_tools(self, pack) -> list[dict[str, Any]]:
        return handler_tools.plan_tools(pack)

    def call_from_plan(self, tool: str, args: dict[str, Any], session: dict[str, Any], lang: str) -> dict[str, Any]:
        return handler_tools.call_from_plan(tool, args, session, lang)

    def plan_form(self, call: dict[str, Any], session: dict[str, Any]) -> dict[str, Any]:
        return handler_tools.plan_form(call, session)

    def call_with_reply(self, call: dict[str, Any], reply: dict[str, Any]) -> dict[str, Any]:
        return handler_tools.call_with_reply(call, reply)

    def call_facts(self, pack, tool: str, args: dict[str, Any]) -> frozenset:
        return handler_tools.facts(pack, tool, args)

    def call_missing(self, pack, parsed, facts: frozenset) -> list[str]:
        return handler_tools.missing(pack, parsed, facts)

    def call_numbers(self, args: dict[str, Any]) -> set[str]:
        return handler_tools.numbers(args)

    def router_context(self, pack, session: dict[str, Any]) -> dict[str, Any]:
        return handler_tools.router_context(pack, session)

    def golden_facts(self, result: dict[str, Any]) -> dict[str, Any]:
        shown = result["reply"].get("viewer_action") or {}
        assets = shown.get("assets") or []
        return {"assets": len(assets), "ids": sorted(a["id"] for a in assets), "rooms": len(shown.get("rooms") or [])}

    def llm_brief(self, pack) -> dict[str, Any]:
        return {"subject": "one building", "arguments": "every level, number, condition and negation",
                "hints": ["Use from_answer when the user means the assets of the last answer ('them', 'those', "
                          "'which ones').", "Write levels by their names, or as the user said them."],
                "off_topic": "not_about_the_building", "pick_state": {"vocabulary": "glossary", "levels": "levels"}}

    def describe_call(self, pack, tool: str, args: dict[str, Any], lang: str) -> str:
        return handler_tools.describe(pack, tool, args, lang)

    # ------------------------------------------------------------------- eval
    def taught_terms(self, pack) -> dict[str, list[str]]:
        return {**super().taught_terms(pack), LEVEL_ALIASES: list(pack.semantic.level_names)}

    def alias_list(self, pack, section: str, term: str) -> tuple[list[str], list[str]]:
        if section != LEVEL_ALIASES:
            return super().alias_list(pack, section, term)
        if term not in pack.semantic.level_names:
            raise ValueError(f"no level named {term}")
        return pack.semantic.vocab.setdefault(LEVEL_ALIASES, {}).setdefault(term, []), [LEVEL_ALIASES, term]


DOMAIN = AecDomain()
