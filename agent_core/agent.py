"""One turn through Memory -> Router & Handler -> MCP -> viewer action -> Eval.

    agent = Agent(Pack.load("packs/snowdon"))
    r = agent.turn("show assets on level L4")
    r = agent.turn("which of them are not operating", r["session"])

Every step is written to ``trace`` with the part of the architecture that took
it (memory / router / llm / mcp / eval), so the reasoning is visible without
reading code.
"""
from __future__ import annotations

import copy
import json
import time
from pathlib import Path
from typing import Any

from . import eval as review
from .llm_planners import Planner
from .mcp import snapshot_client
from .memory import ToolCallMemory, injected_memory
from .pack import Pack
from .router import Parsed, Reading, read
from .router.handlers import ToolResultError
from .router.route import rewrite_fault
from .text import normalize


class SkillRefusal(Exception):
    """A handler tried a tool its playbook does not allow."""


class ToolFailure(Exception):
    """A tool call failed. The turn says so; nothing is cached and nothing is guessed."""


class Agent:
    def __init__(self, pack: Pack, tools=None, planner: Planner | None = None,
                 tool_memory: ToolCallMemory | None = None, candidate_log: str | Path | None = None):
        if tools is None:
            if not pack.facility:
                raise ValueError("pack has no facility.json; pass tools= (an MCP client, or systems.connect(name, pack))")
            tools = snapshot_client(pack.facility)
        self.pack = pack
        self.tools = tools
        self.planner = planner
        self.tool_memory = tool_memory or ToolCallMemory()
        # Eval's review queue. It belongs to the agent, not to one conversation, so a
        # new chat does not empty it. ``candidate_log`` also appends each one to a
        # JSONL file; it stores what people typed, so it is off unless asked for.
        self.candidates: list[dict[str, Any]] = []
        self.candidate_log = Path(candidate_log) if candidate_log else None

    def turn(self, text: str, session: dict[str, Any] | None = None) -> dict[str, Any]:
        domain = self.pack.domain
        return turn_class(domain.handlers)(self, text, copy.deepcopy(session) if session else domain.new_session()).run()

    def add_candidate(self, text: str, turn: int, unknown: list[str], partial: str, reason: str = "") -> None:
        """``reason``: "unknown" (words nothing explains), "unused" (understood, but no handler combines them), or ""."""
        if any(c["text"] == text for c in self.candidates):
            return
        candidate = {"text": text, "turn": turn, "at": int(time.time()), "unknown": unknown, "partial": partial,
                     "reason": reason}
        self.candidates.append(candidate)
        if self.candidate_log:
            with self.candidate_log.open("a", encoding="utf-8") as out:
                out.write(json.dumps(candidate, ensure_ascii=False) + "\n")

    # JSON in, JSON out: what the browser demo calls -------------------------
    def turn_json(self, text: str, session_json: str = "") -> str:
        return json.dumps(self.turn(text, json.loads(session_json) if session_json else None), ensure_ascii=False)

    def review_json(self) -> str:
        return json.dumps({
            "candidates": [{**c, "suggestions": review.suggest(self.pack, c["text"])} for c in self.candidates],
            "terms": review.glossary_terms(self.pack),
        }, ensure_ascii=False)

    def approve_json(self, kind: str, payload_json: str) -> str:
        try:
            payload = json.loads(payload_json)
            if kind == "route":
                result = review.approve_route(self.pack, payload["phrase"], payload["canonical"],
                                              reviewer=payload.get("reviewer", ""))
            elif kind != "alias":
                raise ValueError(f'unknown kind of approval "{kind}" (route or alias)')
            else:
                result = review.approve_alias(self.pack, payload["section"], payload["term"], payload["alias"],
                                              reviewer=payload.get("reviewer", ""))
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            # A refusal, or a request that is not shaped like one: either way an answer, never a crash.
            message = str(exc) if isinstance(exc, ValueError) else f"malformed approval request ({type(exc).__name__}: {exc})"
            return json.dumps({"ok": False, "error": message}, ensure_ascii=False)
        self.candidates = [c for c in self.candidates if not review.now_answered(self.pack, c["text"])]
        return json.dumps({"ok": True, **result}, ensure_ascii=False)

    def call_skill(self, tool: str, args: dict[str, Any], session: dict[str, Any] | None = None) -> dict[str, Any]:
        """Run one skill (a handler called with arguments instead of words), as a turn without a router.

        The domain turns the arguments into the reading a question would have had, so the same
        playbook, tool calls and answer follow. Raises ValueError when the arguments are not ones the
        pack knows. Nothing here checks what a user meant: that is the router's part of a chat turn.
        """
        domain = self.pack.domain
        intent, parsed, state, lang = domain.reading_from_args(self.pack, tool, args)
        session = copy.deepcopy(session) if session else domain.new_session()
        session.update(state)
        turn = turn_class(domain.handlers)(self, f"{tool} {json.dumps(args, ensure_ascii=False)}", session)
        return turn.run_call(tool, intent, parsed, lang)

    def describe_json(self) -> str:
        server = getattr(self.tools, "server_info", None) or getattr(getattr(self.tools, "client", None),
                                                                      "server_info", {})
        tools = getattr(self.tools, "tools", None) or getattr(getattr(self.tools, "client", None), "tools", None) or []
        return json.dumps({
            **self.pack.describe(),
            "learned_routes": [{"id": e["id"], "phrases": e["phrases"], "rewrite": e["rewrite"]}
                               for e in self.pack.routes.episodes],
            "playbooks": {n: {"tools": pb["tools"], "rule": pb["rules"][0] if pb["rules"] else ""}
                          for n, pb in self.pack.skill.playbooks.items()},
            "mcp": {"server": server, "tools": [t.get("name") for t in tools]},
            "llm": "configured" if self.planner else "off",
            "languages": [lang.code for lang in self.pack.languages.all],
            "examples": self.pack.meta.get("examples", {}),
        }, ensure_ascii=False)


class Turn:
    """One turn. The domain's handlers are mixed in behind it (see ``turn_class``), and supply
    ``do_<intent>``, ``answer_to``, ``trace_references`` and ``viewer_action``."""

    def __init__(self, agent: Agent, text: str, session: dict[str, Any]):
        self.agent = agent
        self.pack = agent.pack
        self.session = session
        self.text = text.strip()
        self.trace: list[dict[str, Any]] = []
        self.tool_calls: list[dict[str, Any]] = []
        self.playbook: dict[str, Any] | None = None
        self.reading: Reading | None = None
        self.read_as = ""          # a planner's rewrite, shown with the answer
        self.skill_call: dict[str, Any] | None = None     # the same answer as one skill call, when there is one
        self.called = False        # a skill call: a question back is answered by calling again, not by a reply
        self.failed = False
        self.lang = self.pack.languages.detect(self.text)   # reply in the language of the question

    # ---------------------------------------------------------------- helpers
    def step(self, part: str, layer: str, title: str, detail: Any = None) -> None:
        entry = {"part": part, "layer": layer, "title": title}
        if detail is not None:
            entry["detail"] = detail
        self.trace.append(entry)

    def say(self, key: str, **values: Any) -> str:
        return self.pack.languages.say(self.lang, key, **values)

    def label(self, section: str, value: str) -> str:
        return self.pack.semantic.label(section, value, self.lang)

    def tool(self, name: str, **args: Any) -> Any:
        allowed = (self.playbook or {}).get("tools", [])
        if name not in allowed:
            raise SkillRefusal(f"tool {name} is not in this playbook ({', '.join(allowed) or 'none'})")
        log = _exchange_log(self.agent.tools)
        before = log[-1]["seq"] if log else 0
        call = f"{name}({', '.join(f'{k}={v!r}' for k, v in args.items())})"
        try:
            result, record = self.agent.tool_memory.call(self.agent.tools, name, args)
        except Exception as exc:   # the tool layer is someone else's code: report, do not crash the turn
            self.step("mcp", "error", f"{call} failed", f"{type(exc).__name__}: {exc}")
            raise ToolFailure(f"{name}: {exc}") from exc
        self.tool_calls.append(record)
        if record["cached"]:
            self.step("memory", "tool_calls", f"{call}: reused, {record['rows']} rows",
                      f"cached {record['age_s']} s ago; no MCP call")
            return result
        sent = [ex for ex in (log or []) if ex["seq"] > before]
        for ex in sent:
            req, res = ex["request"], ex["response"]
            asked = (req.get("params") or {}).get("name")
            self.step("mcp", "tools/call", f"{asked} -> {_rows(res)} rows" + (f", {record['ms']} ms" if asked == name else ""),
                      {"request": json.dumps(req, ensure_ascii=False), "response": _summarize_response(res)})
        if not any((ex["request"].get("params") or {}).get("name") == name for ex in sent):
            # An adapter answered this tool name from broader reads of its own (a system in agent_core/systems/).
            # Say so: no MCP message with this name went out.
            record["derived"] = True
            self.step("mcp", "adapter", f"{call} -> {record['rows']} rows, derived by the tool adapter",
                      "no MCP message with this tool name was sent; the adapter answered from "
                      + ("the reads above" if sent else "its earlier reads of the facility"))
        return result

    # ------------------------------------------------------------------- run
    def run(self) -> dict[str, Any]:
        s = self.session
        s["turn"] = int(s.get("turn") or 0) + 1
        norm = normalize(self.text)
        self.step("input", "input", f'"{self.text}"', {"normalized": norm, "language": self.lang})
        if not norm:
            return self.finish("fallback", Parsed(norm=""), text=self.say("empty"), keep=False)

        forced = None
        pending = s.get("pending")
        if pending:
            forced = self.answer_to(pending, norm)
            if forced is not None:
                # Go on with the question that was open, exactly as it had been read.
                self.text, norm, self.lang = pending["text"], pending["norm"], pending.get("lang", self.lang)
            else:
                self.step("memory", "session", "open question dropped: this message is not one of its options")
            s["pending"] = None

        self.reading = self.read(norm, forced)
        intent = self.reading.intent
        if intent == "fallback":
            intent = self.ask_planner()
        self.skill_call = self.pack.domain.skill_call(self.reading, intent, self.session, self.lang)
        if self.skill_call:
            self.step("router", "skill", f'as a skill call: {self.skill_call["tool"]}',
                      json.dumps(self.skill_call["args"], ensure_ascii=False))
        return self.answer(intent)

    def run_call(self, tool: str, intent: str, parsed: Parsed, lang: str) -> dict[str, Any]:
        """A skill called with arguments: the reading is given, so no router and no planner."""
        self.session["turn"] = int(self.session.get("turn") or 0) + 1
        self.session["pending"] = None      # a call is a new question: an older one is no longer open
        self.lang, self.called = lang, True
        self.step("input", "skill", f"skill call: {tool}", self.text)
        self.reading = Reading(norm="", parsed=parsed, intent=intent, reason=f"called as {tool}")
        self.step("router", "skill", f"handler: {intent}", f"from the arguments of {tool}")
        result = self.answer(intent)
        # A question back is answered by calling again with one of its options, not by a chat reply:
        # the call has no words for a reply to complete.
        self.session["pending"] = None
        return result

    def answer(self, intent: str) -> dict[str, Any]:
        """The playbook, the handler and the end of the turn, once it is known how the question reads."""
        p = self.reading.parsed
        self.trace_references(p, intent)

        self.playbook = self.pack.skill.playbook(intent)
        if self.playbook is None:
            self.step("memory", "skill", f"no playbook for {intent}: refused")
            return self.finish(intent, p, text=self.say("no_playbook"))
        self.step("memory", "skill", f"playbook {intent}", {"tools": self.playbook["tools"],
                                                             "rules": self.playbook["rules"]})
        try:
            reply = getattr(self, f"do_{intent}")(p)
        except SkillRefusal as exc:
            self.step("memory", "skill", "refused", str(exc))
            reply = {"text": self.say("refused")}
        except (ToolFailure, ToolResultError) as exc:
            self.session["pending"], self.failed = None, True
            reply = {"text": self.say("tool_failed", error=str(exc))}
        return self.finish(intent, p, **reply)

    def read(self, norm: str, forced: dict[str, Any] | None, after: str = "") -> Reading:
        reading = read(self.pack, norm, self.session, forced)
        if forced is None:
            for note in reading.notes:
                self.step("router", "learned", "learned route " + note)
            if reading.route:
                route = reading.route
                self.step("router", "learned", f'learned route {route["id"]}: read as "{route["rewrite"]}"',
                          {"matched phrase": route["phrase"],
                           **({"kept from your words": route["carried"]} if route["carried"] else {})})
            elif not reading.notes:
                self.step("router", "learned", "no learned route matched")
        for h in reading.parsed.hits:
            self.step("memory", "semantic", f'{h["kind"]}: "{h["said"]}" -> {h["means"]}')
        if not reading.parsed.hits:
            self.step("memory", "semantic", "no facility words recognised")
        if reading.parsed.unknown:
            self.step("memory", "semantic", "not understood: " + ", ".join(reading.parsed.unknown),
                      "no rule, glossary entry or learned route explains these words")
        if reading.parsed.blocked in ("unused", "referent"):
            self.step("router", "rules", "understood but not usable here: " + ", ".join(reading.parsed.unused),
                      "the handler that matched would have ignored it" if reading.parsed.blocked == "unused"
                      else "no earlier answer for the pronoun to refer to")
        self.step("router", "rules", f"handler: {reading.intent}", reading.reason + after)
        return reading

    def ask_planner(self) -> str:
        """No handler matched. An LLM planner, if there is one, may offer ONE question to try instead."""
        memory = injected_memory(self.pack, self.session)
        size = {"handlers": len(memory["handlers"]), "glossary terms": sum(map(len, memory["glossary"].values())),
                "learned routes": len(memory["learned_routes"])}
        planner = self.agent.planner
        if planner is None:
            self.step("llm", "llm", "no handler matched; an LLM would plan here (off in this demo)",
                      {"would inject": size})
            return "fallback"
        try:
            rewrite = planner.plan(self.text, memory)
        except Exception as exc:   # a failing model must be visible, never a silent fallback
            self.step("llm", "llm", "the LLM planner failed", f"{type(exc).__name__}: {exc}")
            return "fallback"
        if not rewrite:
            self.step("llm", "llm", "the LLM planner returned nothing", {"injected": size})
            return "fallback"
        self.step("llm", "llm", f'LLM planner read it as "{rewrite}"', {"injected": size})
        first = self.reading
        second = self.read(normalize(rewrite), None, after=" (after the LLM rewrite)")
        if second.intent == "fallback":
            return "fallback"
        fault = rewrite_fault(self.pack, first, second)
        if fault:           # a rewrite may explain words; it may not make the question wider
            self.step("llm", "llm", "LLM rewrite not used: it drops part of the question", fault)
            return "fallback"
        self.reading, self.read_as = second, rewrite
        return second.intent

    def finish(self, intent: str, p: Parsed, text: str, items: list | None = None, options: list | None = None,
               remember: dict | None = None, keep: bool = True, missed: bool = False,
               **shown: Any) -> dict[str, Any]:
        """End the turn. ``shown`` is whatever else the handler returned: it goes to ``viewer_action``.

        ``missed``: the handler found nothing to answer about (no such room, level or asset).
        """
        s = self.session
        if remember:
            s.update(remember)
            self.step("memory", "session", "remembered for the next turn",
                      {k: (v if not isinstance(v, list) else f"{len(v)} items") for k, v in remember.items()})
        referent = self.pack.domain.referent
        if referent and intent != "fallback" and referent not in (remember or {}) and not s.get("pending") \
                and not self.failed and not missed:
            # This answer listed nothing a pronoun can point at (rooms, a count, help), so "them" and "it"
            # have no referent any more. A refusal, a clarifying question, or a question about something
            # that does not exist ("room 999") leaves the earlier list in place.
            s[referent] = None
        if intent == "fallback":
            if keep and p.blocked != "referent":
                self.agent.add_candidate(self.text, s["turn"], list(p.unknown) or list(p.unused), p.partial,
                                         p.blocked)
                self.step("eval", "eval", "kept as a candidate for review; learned only after a person approves it")
        else:
            s["last_intent"] = intent
        if self.read_as:
            text = self.say("read_as", question=self.read_as) + "\n" + text
        # What this answer left for "it" and "them" to point at; None when it left nothing new.
        listed = s.get(referent) if referent and referent in (remember or {}) else None
        viewer = self.viewer_action(**shown)
        return {
            "reply": {"text": text, "items": items or [], "options": options or [], "viewer_action": viewer,
                      "intent": intent, "language": self.lang, "not_understood": list(p.unknown),
                      "not_used": list(p.unused), "read_as": self.read_as},
            "trace": self.trace,
            "tool_calls": self.tool_calls,
            "skill_call": self.skill_call,
            "listed": listed,
            "failed": self.failed,             # a tool failed: the reply says so, and holds no answer
            "session": s,
            "memory": {"tool_cache": {"entries": len(self.agent.tool_memory.cache),
                                      "calls": self.agent.tool_memory.calls, "hits": self.agent.tool_memory.hits}},
            "eval": {"waiting": len(self.agent.candidates)},
        }


_TURNS: dict[type, type] = {}


def turn_class(handlers: type) -> type:
    """The turn with a domain's handlers mixed in.

    ``Turn`` comes first, so handlers add to a turn and cannot replace a part
    of it: a handlers class that defines ``tool`` or ``finish`` changes nothing.
    """
    if handlers not in _TURNS:
        _TURNS[handlers] = type(f"Turn[{handlers.__name__}]", (Turn, handlers), {})
    return _TURNS[handlers]


def _exchange_log(tools) -> list | None:
    if hasattr(tools, "exchanges"):
        return tools.exchanges
    client = getattr(tools, "client", None)
    return getattr(client, "exchanges", None)


def _payload(response: dict[str, Any]) -> Any:
    result = response.get("result") or {}
    structured = result.get("structuredContent")
    return structured.get("result") if isinstance(structured, dict) and "result" in structured else structured


def _rows(response: dict[str, Any]) -> Any:
    data = _payload(response)
    return len(data) if isinstance(data, list) else ("?" if data is None else 1)


def _summarize_response(response: dict[str, Any]) -> str:
    data = _payload(response)
    if isinstance(data, list):
        first = json.dumps(data[0], ensure_ascii=False)[:160] if data else ""
        return f"{len(data)} items" + (f"; first: {first}..." if first else "")
    text = json.dumps(response, ensure_ascii=False)
    return text[:240] + ("..." if len(text) > 240 else "")
