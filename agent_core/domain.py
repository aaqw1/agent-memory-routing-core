"""What the core asks of a domain: the logic of one field of work.

The core reads a question word by word, remembers, learns a reviewed route,
calls tools and refuses rather than guess. It does not know what a level, a
bin or a pallet is. A domain supplies that, as one ``Domain`` subclass:

- reading     ``reader``: a ``router.Reader`` subclass, the core's reading steps plus the domain's
              own, in the order its words need; ``pick``: which handler a reading goes to; ``uses``:
              the slots each handler does something with (any other word stops it); ``refer_back``:
              what "them", "the ... ones" and "there" point at
- words       ``locale``: its own words and replies, one ``<code>.json`` per language, merged over
              ``agent_core/locale``; ``semantic``: the glossary lookups it needs, with
              ``alias_sections`` and ``word_sections``
- answering   ``handlers``: one ``do_<intent>(p)`` method per kind of question, also how an open
              question is answered and what a viewer is told to show; ``new_session`` and
              ``referent``: what a conversation remembers, and the key "it" and "them" point at
- data        ``snapshot_tools``: its data tools over a pack's recorded ``facility.json``
- LLM         ``router_context``: its words and rules; ``llm_brief``: how the instructions name its
              subject; ``handler_tools`` (optional): the handlers as tools, called with arguments
              instead of words. The LLM proposes one, ``router/check.py`` compares calls in this
              form, and an LLM app can call them over MCP (``mcp/handler_server.py``)
- Eval        ``taught_terms`` and ``alias_list``: the glossary terms Eval may teach a new word for;
              ``clarifies``; ``golden_facts``: what a test question may check about an answer

Every hook has a default (below), so a domain overrides only what it has.

This is logic, not memory: what the words of one site mean, its playbooks and
its learned routes are data, and live in that site's pack. A pack names its
domain in ``pack.json`` (``"domain": "aec"``).

    from agent_core import Pack
    pack = Pack.load("path/to/pack")                    # its pack.json names the domain
    pack = Pack.load("path/to/pack", domain=mine)       # or pass a Domain object from your own code

The domains themselves are not part of the core. Each is a folder of the
``domains`` package, beside ``agent_core``, with ``DOMAIN = YourDomain()`` in its
``__init__.py``; ``load`` finds it by name. To add one, add a folder there: no
list has to be edited, and no core file. A name in ``pack.json`` must be a plain
identifier, so a data file can only pick a domain that is in that folder.
``domains/aec/`` (buildings) is the full example; ``tests/test_second_domain.py``
is a small one, a warehouse written in one file.
"""
from __future__ import annotations

import importlib
from pathlib import Path
from types import ModuleType
from typing import Any

from . import lang, registry
from .mcp.snapshot import SnapshotTools
from .memory.semantic import SemanticMemory
from .memory.session import new_session
from .router.handlers import CoreHandlers
from .router.rules import Parsed, Reader

FOLDER = "domains"      # the package, beside agent_core, that holds one folder per domain


class Domain:
    """What the core asks of a domain. The defaults answer nothing but help, a known gap and "can't answer"."""

    name: str = ""
    handlers: type = CoreHandlers       # mixed into the turn: one ``do_<intent>(p)`` per intent
    referent: str | None = None         # the session key "it" and "them" point at; None: no pronouns here
    clarifies: frozenset = frozenset()  # intents that only ask a question back: Eval teaches no route to one
    alias_sections: tuple = ()          # glossary sections shaped {term: {"aliases": [...]}}
    word_sections: tuple = ()           # glossary sections that are flat word lists
    reader: type = Reader               # reads a question into a Parsed: the core's steps and the domain's own
    uses: dict = {}                     # intent -> the slots its handler does something with; any other stops it
    # Its own words and replies: the folder of its <code>.json files, merged over agent_core/locale. Not found
    # by convention: a domain sets it, e.g. ``locale = Path(__file__).resolve().parent / "locale"``.
    locale: Path | None = None
    locale_word_keys: tuple = ()        # keys of those files whose words the reader uses (Eval may not reuse them)
    locale_pattern_keys: tuple = ()     # the same, for keys that hold patterns

    # ---------------------------------------------------------------- reading
    def pick(self, parsed: Parsed, session: dict[str, Any]) -> tuple[str, str]:
        """(intent, reason): which handler answers, after help and a known gap. The rules are tried in an
        order the domain documents; the first that matches wins. The core then refuses it when the question
        holds words nothing explained, or more than the handler uses (``uses``)."""
        return "fallback", "no rule matched"

    def refer_back(self, parsed: Parsed, session: dict[str, Any], ones: str, which: str, there: str) -> None:
        """Before ``pick``: what "the ... ones" (``ones``), "which ones" (``which``) and "there" (``there``)
        point at, when the question names nothing itself. Each is the words said, or "".

        The default: after an answer that listed items (the session holds ``referent``), "which ones" and
        "the ... ones" with a condition ("which ones are over 10") mean those items, as "them" does (the
        ``set`` flag, which a handler must use). A question that names its own scope (an id, or a field of the
        domain's own reading, "the ones in bin B7") or no condition asks afresh. "there" is not understood:
        only a domain that knows places can say which one it points at."""
        if parsed.ids or parsed.flags & {"one", "set"}:
            return
        said = which or ones
        if said and parsed.has_filter and not parsed.own_said() and self.referent \
                and session.get(self.referent) is not None:
            parsed.flags.add("set")
            parsed.said["set"] = said
            parsed.hits.append({"kind": "pronoun", "said": said, "means": "the items of the last answer"})
        if there:
            parsed.unknown.append(there)
            parsed.flags.add("no_place")

    # ---------------------------------------------------------------- session
    def new_session(self) -> dict[str, Any]:
        """A fresh conversation. Plain JSON, so any transport (web page, HTTP, CLI) can carry it."""
        return new_session()

    def apply_answer(self, parsed, answer: dict[str, Any]) -> None:
        """Put the answer to an open question (what the handlers' ``answer_to`` returned) into the reading."""

    # ----------------------------------------------------------------- memory
    def languages(self) -> lang.Languages:
        """Every language: the core's words with this domain's own (``locale``) merged in."""
        return lang.load(self.locale, self.locale_word_keys, self.locale_pattern_keys)

    def semantic(self, glossary: dict[str, Any], meta: dict[str, Any], facility: dict[str, Any] | None) -> SemanticMemory:
        """The pack's glossary (``glossary.json``) as semantic memory. ``meta`` is ``pack.json``; ``facility`` the
        snapshot, when the pack has one (a domain may take names from it, as buildings take their levels)."""
        return SemanticMemory(glossary, self.alias_sections, self.word_sections)

    def describe(self, pack) -> dict[str, Any]:
        """What a pack of this domain adds to ``Pack.describe()`` (counts only, no data)."""
        return {}

    # ------------------------------------------------------------------- eval
    def taught_terms(self, pack) -> dict[str, list[str]]:
        """Every term a reviewer may teach a new word for, by glossary section."""
        vocab = pack.semantic.vocab
        return {section: sorted(vocab.get(section) or {}) for section in self.alias_sections}

    def alias_list(self, pack, section: str, term: str) -> tuple[list[str], list[str]]:
        """The list a new word for ``term`` is added to, and where that list is in glossary.json.

        Raises ValueError when the term does not exist: nothing is created for it.
        """
        entry = (pack.semantic.vocab.get(section) or {}).get(term)
        if entry is None:
            raise ValueError(f"no {section} term named {term}")
        return entry.setdefault("aliases", []), [section, term, "aliases"]


    # ------------------------------------------------------------- data tools
    def snapshot_tools(self, facility: dict[str, Any]) -> SnapshotTools:
        """The data tools the handlers call, answered from a recorded snapshot (a pack's ``facility.json``).
        A domain without them is given its tools: ``Agent(pack, tools=...)``."""
        return SnapshotTools(facility)

    # ---------------------------------------------------------- handler tools
    def handler_tools(self, pack) -> list[dict[str, Any]]:
        """The handlers as MCP tools (name, description, inputSchema, ...). A domain may offer none."""
        return []

    def handler_call(self, reading, intent: str, session: dict[str, Any], lang: str) -> dict[str, Any] | None:
        """The same answer as one handler-tool call, ``{"tool", "args"}``; None when no handler tool gives it
        (help, a known gap, no handler, a question the router asks before any handler runs)."""
        return None

    def reading_from_args(self, pack, tool: str, args: dict[str, Any]) -> tuple[str, Any, dict[str, Any], str]:
        """(intent, reading, session keys, reply language) for a handler-tool call. Raises ValueError for a tool or
        an argument the pack does not know."""
        raise ValueError(f'this domain offers no handler tools (asked for "{tool}")')

    def handler_output(self, result: dict[str, Any]) -> dict[str, Any]:
        """What a handler-tool call returns to an MCP client, from the turn's result."""
        return {"text": result["reply"]["text"]}

    # Checking an LLM's call against the rules' reading (router/check.py). A domain without handler tools has none.
    def plan_tools(self, pack) -> list[dict[str, Any]]:
        """The handler tools as the LLM sees them (no asset keys)."""
        return []

    def call_from_plan(self, tool: str, args: dict[str, Any], session: dict[str, Any], lang: str) -> dict[str, Any]:
        """An LLM's call as the handler tool takes it. LookupError: it refers to an earlier list there is none of."""
        raise ValueError("this domain offers no skills")

    def plan_form(self, call: dict[str, Any], session: dict[str, Any]) -> dict[str, Any]:
        """A handler-tool call (as ``handler_call`` gives it) in the form the LLM writes, for ``call_from_plan``."""
        return {"tool": call["tool"], "args": dict(call["args"])}

    def call_with_reply(self, call: dict[str, Any], reply: dict[str, Any]) -> dict[str, Any]:
        """A call that asked a question back, completed by the reply (what ``answer_to`` read from it)."""
        raise ValueError("this domain offers no skills")

    def call_facts(self, pack, tool: str, args: dict[str, Any]) -> frozenset:
        """What a call asks, as plain values (tuples): equal facts, equal answers. ValueError for a call it cannot
        run. ``router/check.py`` reads some facts by name: ``("intent", ...)`` says how the handler shows the
        answer and ``("kind", ...)`` what sort of answer it is, so neither is listed as a condition a call adds;
        ``("sort", field, direction)`` and ``("limit", n)`` order a list, and a call that adds only those, with
        ``("limit", "all")``, shows the same items. Name a condition anything else."""
        raise ValueError("this domain offers no skills")

    def call_missing(self, pack, parsed, facts: frozenset) -> list[str]:
        """What the rules read in a question that a call with these facts leaves out or changes."""
        return []

    def call_numbers(self, args: dict[str, Any]) -> set[str]:
        """Every number a call's arguments carry."""
        return set()

    def describe_call(self, pack, tool: str, args: dict[str, Any], lang: str) -> str:
        """A call in plain words, for "did you mean ...?"."""
        return f"{tool} {args}"

    def router_context(self, pack, session: dict[str, Any]) -> dict[str, Any]:
        """What the LLM is told about this site's words and rules, and the conversation (``session``): words and
        rules only, never facility data. The core adds the playbooks and the learned phrasings."""
        return {}

    def golden_facts(self, result: dict[str, Any]) -> dict[str, Any]:
        """What a golden case (``evals.jsonl``) may state about one answer beyond the core's facts (intent,
        language, the words not understood or not used, an open question, the reply text). A list is
        compared in any order."""
        return {}

    def llm_brief(self, pack) -> dict[str, Any]:
        """How the LLM's instructions speak of this domain: some keys of ``memory.injected.BRIEF``. A key left
        out keeps the default there ("one site")."""
        return {}


def folder() -> ModuleType:
    """The ``domains`` package. It is found as ``agent_core`` is: the folder that holds both must be on
    ``sys.path``, as it is when you run from there."""
    return importlib.import_module(FOLDER)


def names() -> list[str]:
    """The domains there are."""
    return registry.names(folder())


def load(name: str | None) -> Domain:
    """The domain ``name``, as a pack's ``pack.json`` names it."""
    if not name:
        known = ", ".join(names()) or "none"
        raise ValueError(f'the pack names no domain: add "domain" to its pack.json (known: {known})')
    return registry.find(folder(), name, "domain").DOMAIN
