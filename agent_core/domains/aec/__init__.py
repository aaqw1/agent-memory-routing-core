"""AEC: buildings. Levels, rooms and tagged equipment, read from a twin or a model through MCP tools.

- ``handlers.py``  one handler per kind of question, the reading of an answer to "which level?" or
                   "which one?", and the viewer action (isolate and fit assets, rooms, levels)
- ``skills.py``    the same handlers as three MCP tools, called with arguments instead of words
- this file        what a conversation remembers, what a planner is given, what Eval may teach

Still outside this folder, and written for buildings: the rules that read a
question (``router/rules.py``), the glossary lookups (``memory/semantic.py``)
and the building words in ``locale/``.
"""
from __future__ import annotations

from typing import Any

from .. import Domain
from ...memory.semantic import ALIAS_SECTIONS
from . import skills
from .handlers import Handlers

LEVEL_ALIASES = "level_aliases"         # a level has no glossary entry of its own: its other names are listed here


class AecDomain(Domain):
    name = "aec"
    handlers = Handlers
    referent = "last_assets"
    clarifies = frozenset({"clarify_level"})
    alias_sections = ALIAS_SECTIONS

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

    # ---------------------------------------------------------------- planner
    def planner_context(self, pack, session: dict[str, Any]) -> dict[str, Any]:
        vocab = pack.semantic.vocab
        return {
            "glossary": {section: sorted(vocab[section]) for section in ALIAS_SECTIONS if vocab.get(section)},
            "levels": list(pack.semantic.level_names),
            "session": ({"last_level": session["last_level"]} if session.get("last_level") else {})
                       | {"last_assets": len(session.get("last_assets") or [])},
        }

    # ----------------------------------------------------------------- skills
    def skill_tools(self, pack) -> list[dict[str, Any]]:
        return skills.tools(pack)

    def skill_call(self, reading, intent: str, session: dict[str, Any], lang: str) -> dict[str, Any] | None:
        return skills.call_from_reading(reading, intent, session, lang)

    def reading_from_args(self, pack, tool: str, args: dict[str, Any]):
        return skills.reading_from_args(pack, tool, args)

    def skill_output(self, result: dict[str, Any]) -> dict[str, Any]:
        return skills.output(result)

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
