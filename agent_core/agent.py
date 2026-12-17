"""One turn through Memory -> Router & Handler -> MCP -> viewer action -> Eval.

    agent = Agent(Pack.load("examples/snowdon/pack"))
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
from .llm import Planner
from .mcp import snapshot_client
from .memory import ToolCallMemory, routed_memory
from .pack import Pack
from .router import Parsed, Reading, read
from .router.check import CHECKED, CHOOSE, CONFIRM, LLM as LLM_ANSWER, before_llm, decide, known_question_call
from .router.handlers import ToolResultError
from .lang import DEFAULT
from .text import normalize

MODES = ("decide", "shadow")


class SkillRefusal(Exception):
    """A handler tried a tool its playbook does not allow."""


class ToolFailure(Exception):
    """A tool call failed. The turn says so; nothing is cached and nothing is guessed."""


class Agent:
    def __init__(self, pack: Pack, tools=None, llm: Planner | None = None,
                 tool_memory: ToolCallMemory | None = None, candidate_log: str | Path | None = None,
                 llm_log: str | Path | None = None, llm_mode: str = "decide", every_question: bool = False):
        if tools is None:
            if not pack.facility:
                raise ValueError("pack has no facility.json; pass tools= (an MCP client, or systems.connect(name, pack))")
            tools = snapshot_client(pack)
        self.pack = pack
        self.tools = tools
        self.tool_memory = tool_memory or ToolCallMemory()
        # Eval's review queue. It belongs to the agent, not to one conversation, so a
        # new chat does not empty it. ``candidate_log`` also appends each one to a
        # JSONL file; it stores what people typed, so it is off unless asked for.
        self.candidates: list[dict[str, Any]] = []
        self.candidate_log = Path(candidate_log) if candidate_log else None
        # The LLM (optional): ``route(question, memory, tools)`` gives one tool call, or says none fits. Rules
        # first: it is asked only when the rules did not read every word, and router/check.py decides what
        # the agent does with its call (answer, ask "did you mean ...?" first, or refuse). It never answers
        # by itself. ``llm_log`` appends one JSON line per question it was asked.
        self.llm = llm
        self.llm_log = Path(llm_log) if llm_log else None
        # For benchmarks only (scripts/bench_router.py): "shadow" records what the agent would do with the
        # call and answers as the rules read it; ``every_question`` asks the LLM about every question too.
        if llm_mode not in MODES:
            raise ValueError(f'llm_mode is one of {", ".join(MODES)}')
        if every_question and (llm_mode != "shadow" or llm is None):
            raise ValueError('every_question is a benchmark option: use it with an llm and llm_mode="shadow"')
        self.llm_mode, self.every_question = llm_mode, every_question

    def turn(self, text: str, session: dict[str, Any] | None = None) -> dict[str, Any]:
        domain = self.pack.domain
        return turn_class(domain.handlers)(self, text, copy.deepcopy(session) if session else domain.new_session()).run()

    def add_candidate(self, text: str, turn: int, unknown: list[str], partial: str, reason: str = "",
                      context: list | None = None, **more: Any) -> None:
        """``reason``: "unknown" (words nothing explains), "unused" (understood, but no handler combines them),
        "llm" (answered or asked about with an LLM's call the rules could not check), or "".
        ``context``: where in a conversation it was asked (the last answer's handler, whether "it" had something
        to point at, whether a question back was open). The same words in another place are another candidate:
        "which of them" after a list of rooms is not "which of them" after a list of assets.
        ``more``: what else a reviewer needs (for "llm": the LLM's call, the rules' call, the row)."""
        context = list(context or [])
        if any(c["text"] == text and c.get("context", []) == context for c in self.candidates):
            return
        candidate = {"text": text, "turn": turn, "at": int(time.time()), "unknown": unknown, "partial": partial,
                     "reason": reason, "context": context, **more}
        self.candidates.append(candidate)
        if self.candidate_log:
            with self.candidate_log.open("a", encoding="utf-8") as out:
                out.write(json.dumps(candidate, ensure_ascii=False) + "\n")

    def note_candidate(self, text: str, **fields: Any) -> None:
        """Add what happened next (the user confirmed, declined, chose) to a waiting candidate."""
        for candidate in reversed(self.candidates):
            if candidate["text"] == text:
                candidate.update(fields)
                if self.candidate_log:
                    with self.candidate_log.open("a", encoding="utf-8") as out:
                        out.write(json.dumps({"text": text, "at": int(time.time()), **fields}, ensure_ascii=False) + "\n")
                return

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

    def call_handler(self, tool: str, args: dict[str, Any], session: dict[str, Any] | None = None) -> dict[str, Any]:
        """Run one handler tool (a handler called with arguments instead of words), as a turn without a router.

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
            "llm": "configured" if self.llm else "off",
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
        self.read_as = ""          # the LLM's call in plain words, when the answer is that call's
        self.handler_call: dict[str, Any] | None = None     # the same answer as one handler-tool call, when there is one
        self.llm_record: dict[str, Any] | None = None     # what the LLM proposed and what followed, when asked
        self.outcome = None                 # what router/check.py decided about the LLM's call
        self.call_in_use: dict[str, Any] | None = None     # an LLM's call this turn answers with
        self.called = False        # a handler-tool call: a question back is answered by calling again, not by a reply
        self.context: list = []    # where in the conversation this was asked, for Eval (see Agent.add_candidate)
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
        referent = self.pack.domain.referent
        self.context = [s.get("last_intent"), bool(referent and s.get(referent)), bool(s.get("pending"))]
        s["turn"] = int(s.get("turn") or 0) + 1
        norm = normalize(self.text)
        self.step("input", "input", f'"{self.text}"', {"normalized": norm, "language": self.lang})
        if not norm:
            return self.finish("fallback", Parsed(norm=""), text=self.say("empty"), keep=False)

        forced = None
        pending = s.get("pending")
        if pending and (pending.get("call") or pending.get("calls")):
            s["pending"] = None
            done = self.complete_call(pending, norm)
            if done is not None:
                return done
            self.step("memory", "session", "open question dropped: this message is not one of its options")
        elif pending:
            forced = self.answer_to(pending, norm)
            if forced is not None:
                # Go on with the question that was open, exactly as it had been read.
                self.text, norm, self.lang = pending["text"], pending["norm"], pending.get("lang", self.lang)
            else:
                self.step("memory", "session", "open question dropped: this message is not one of its options")
            s["pending"] = None

        self.reading = self.read(norm, forced)
        # Rules first: the LLM is asked only when they did not read every word. An answer to an open question
        # is the agent's, never the LLM's.
        if forced is None and (self.reading.intent == "fallback" or self.agent.every_question):
            self.consult(norm)
            if self.agent.llm and self.agent.llm_mode == "decide":
                acted = self.act()
                if acted is not None:
                    return acted
        intent = self.reading.intent
        self.handler_call = self.pack.domain.handler_call(self.reading, intent, self.session, self.lang)
        if self.handler_call:
            self.step("router", "handler_tool", f'as a handler-tool call: {self.handler_call["tool"]}',
                      json.dumps(self.handler_call["args"], ensure_ascii=False))
        return self.answer(intent)

    def run_call(self, tool: str, intent: str, parsed: Parsed, lang: str) -> dict[str, Any]:
        """A handler tool called with arguments: the reading is given, so no router and no LLM."""
        self.session["turn"] = int(self.session.get("turn") or 0) + 1
        self.session["pending"] = None      # a call is a new question: an older one is no longer open
        self.lang, self.called = lang, True
        self.step("input", "handler_tool", f"handler-tool call: {tool}", self.text)
        self.reading = Reading(norm="", parsed=parsed, intent=intent, reason=f"called as {tool}")
        self.step("router", "handler_tool", f"handler: {intent}", f"from the arguments of {tool}")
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

    def read(self, norm: str, forced: dict[str, Any] | None) -> Reading:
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
        self.step("router", "rules", f"handler: {reading.intent}", reading.reason)
        return reading

    # ----------------------------------------------------------- the LLM
    def consult(self, norm: str) -> None:
        """The rules did not read every word (or a benchmark asks about every question). Ask the LLM for one
        tool call, with the site's words and rules injected, and decide with router/check.py what follows."""
        llm, memory = self.agent.llm, routed_memory(self.pack, self.session)
        first = None if self.agent.every_question else before_llm(self.pack, self.reading, norm)
        if first is not None:       # "it" with nothing to point at, "except", a known gap: no call changes these
            self.step("llm", "llm", f"LLM not asked: {first.reason}", f"row {first.row} of router/check.py")
            return
        if llm is None:
            glossary, sized = memory.get("glossary"), (dict, list, tuple, set, frozenset)
            terms = sum(len(v) for v in glossary.values() if isinstance(v, sized)) if isinstance(glossary, dict) \
                else len(glossary) if isinstance(glossary, sized) else 0
            size = {"tools": len(self.pack.domain.plan_tools(self.pack)), "glossary terms": terms,
                    "learned phrasings": len(memory.get("learned_phrasings", []))}
            self.step("llm", "llm", "the rules did not read every word; an LLM would be asked here (off in this demo)",
                      {"would inject": size})
            return
        try:
            proposal = llm.route(self.text, memory, self.pack.domain.plan_tools(self.pack))
        except Exception as exc:   # a model that raises is a failure on record, never a crash of the turn
            proposal = {"error": f"{type(exc).__name__}: {exc}"}
        if not isinstance(proposal, dict):
            proposal = {"error": f"the model returned {type(proposal).__name__}, not an object"}
        call = proposal
        if "question" in proposal:  # a model that can only pick named a known question: the rules read it
            call = known_question_call(self.pack, str(proposal["question"]), self.session, self.lang)
        outcome = self.outcome = decide(self.pack, self.reading, norm, self.session, self.lang, call)
        ran = None
        if self.agent.llm_mode == "shadow" and outcome.call and outcome.action in (LLM_ANSWER, CONFIRM, CHOOSE, CHECKED):
            # What the LLM's call would have shown, on the same data. A copy of the session: nothing is kept.
            try:
                result = self.agent.call_handler(outcome.call["tool"], outcome.call["args"], self.session)
                ran = {"intent": result["reply"]["intent"], "listed": result["listed"],
                       "asked_back": bool(result["reply"]["options"]), "failed": result["failed"]}
            except ValueError as exc:
                ran = {"error": str(exc)}
        p = self.reading.parsed
        self.llm_record = {
            "turn": self.session.get("turn"), "question": self.text, "language": self.lang,
            "memory_version": memory["version"],
            "rules": {"intent": self.reading.intent, "partial": p.partial, "blocked": p.blocked,
                      "said": sorted(p.said), "unknown": list(p.unknown)},
            "proposal": {k: v for k, v in proposal.items() if k != "meta"}, "meta": proposal.get("meta", {}),
            "outcome": outcome.as_dict(), "ran": ran,
        }
        shadow = self.agent.llm_mode == "shadow"
        self.step("llm", "llm", f"LLM: row {outcome.row}, {outcome.action}" + (" (recorded only)" if shadow else ""),
                  {"reason": outcome.reason, **({"proposed": proposal["question"]} if "question" in proposal else {}),
                   **({"call": outcome.call} if outcome.call else {}),
                   **({"note": "recorded only; the answer below is the rules' own"} if shadow else {})})
        if self.agent.llm_log:
            with self.agent.llm_log.open("a", encoding="utf-8") as out:
                out.write(json.dumps(self.llm_record, ensure_ascii=False) + "\n")

    def act(self) -> dict[str, Any] | None:
        """Act on what router/check.py decided about the LLM's call. None: go on as the rules read it (their
        refusal, or their question about what "it" means); the row and its reason are in the trace."""
        outcome, domain = self.outcome, self.pack.domain
        if outcome is None or outcome.action not in (LLM_ANSWER, CONFIRM):
            return None
        p = self.reading.parsed
        unread = ", ".join(p.unknown or p.unused)
        # Every reading the rules could not check goes to Eval, with both calls; the user's reply is added there.
        self.agent.add_candidate(self.text, self.session["turn"], list(p.unknown) or list(p.unused), p.partial,
                                 "llm", self.context, row=outcome.row, llm_call=outcome.call,
                                 rules_call=outcome.rules_call)
        self.step("eval", "eval", "kept as a candidate for review, with the LLM's call")
        reading = domain.describe_call(self.pack, outcome.call["tool"], outcome.call["args"], self.lang)
        if outcome.action == LLM_ANSWER:
            result = self.run_stored_call(outcome.call)
            result["reply"]["text"] = self.say("read_as_unchecked", words=unread, reading=reading) + "\n" \
                + result["reply"]["text"]
            result["reply"]["not_understood"], result["reply"]["not_used"] = list(p.unknown), list(p.unused)
            if (self.session.get("pending") or {}).get("call"):     # it asked back: say it again with the answer
                self.session["pending"]["unread"] = unread
            return result
        yes, no = self.say_list("yes_replies")[0], self.say_list("no_replies")[0]
        question = self.say("confirm_question", reading=reading)
        self.ask("confirm", question, [yes, no], call=outcome.call)
        return self.finish("fallback", p, text=question, options=[yes, no], keep=False)

    def complete_call(self, pending: dict[str, Any], norm: str) -> dict[str, Any] | None:
        """The reply to a question an LLM's call left open. None when the message does not answer it."""
        langs, slot, asked_in = self.pack.languages, pending.get("slot"), self.lang
        self.lang = pending.get("lang", self.lang)     # an answer to the question goes on in its language
        self.reading = Reading(norm=pending.get("norm", ""), parsed=Parsed(norm=""), intent="fallback",
                               reason="the reply to an open question")
        if slot == "confirm":
            if norm in langs.words("yes_replies"):
                self.agent.note_candidate(pending["text"], user="confirmed")
                self.step("memory", "session", "confirmed: answering the LLM's reading")
                return self.run_stored_call(pending["call"])
            if norm in langs.words("no_replies"):
                self.agent.note_candidate(pending["text"], user="declined")
                self.step("memory", "session", "not confirmed: the LLM's reading is dropped")
                return self.finish("fallback", Parsed(norm=""), text=self.say("llm_declined"), keep=False)
            self.lang = asked_in        # not an answer: a new question, in its own language
            return None
        forced = self.answer_to(pending, norm)       # "which level?" or "which one?" asked by the call itself
        if forced is None:
            self.lang = asked_in
            return None
        try:
            call = self.pack.domain.call_with_reply(pending["call"], forced)
            result = self.run_stored_call(call)
            if pending.get("unread"):   # answered at once, unchecked, when it asked back: still unchecked
                reading = self.pack.domain.describe_call(self.pack, call["tool"], call["args"], self.lang)
                result["reply"]["text"] = self.say("read_as_unchecked", words=pending["unread"], reading=reading) \
                    + "\n" + result["reply"]["text"]
            return result
        except ValueError as exc:       # the reply made a call the pack does not know: say so, guess nothing
            self.step("router", "handler_tool", "the completed call was refused", str(exc))
            return self.finish("fallback", Parsed(norm=""), text=self.say("refused"), keep=False)

    def run_stored_call(self, call: dict[str, Any]) -> dict[str, Any]:
        """Answer with a call the LLM proposed (a handler-tool call), through the same playbook and handler."""
        intent, parsed, state, lang = self.pack.domain.reading_from_args(self.pack, call["tool"], call["args"])
        self.session.update(state)
        self.lang, self.call_in_use, self.handler_call = lang, call, call
        self.read_as = self.pack.domain.describe_call(self.pack, call["tool"], call["args"], lang)
        self.reading = Reading(norm=self.reading.norm if self.reading else "", parsed=parsed, intent=intent,
                               reason="the LLM's call, checked by router/check.py")
        self.step("router", "handler_tool", f'answered with the LLM\'s call: {call["tool"]}',
                  json.dumps(call["args"], ensure_ascii=False))
        return self.answer(intent)

    def say_list(self, key: str) -> list[str]:
        langs = self.pack.languages
        return (langs.by_code.get(self.lang) or langs.by_code[DEFAULT]).data.get(key) \
            or langs.by_code[DEFAULT].data[key]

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
                                         p.blocked, self.context)
                self.step("eval", "eval", "kept as a candidate for review; learned only after a person approves it")
        else:
            s["last_intent"] = intent
        # What this answer left for "it" and "them" to point at; None when it left nothing new.
        listed = s.get(referent) if referent and referent in (remember or {}) else None
        viewer = self.viewer_action(**shown)
        return {
            "reply": {"text": text, "items": items or [], "options": options or [], "viewer_action": viewer,
                      "intent": intent, "language": self.lang, "not_understood": list(p.unknown),
                      "not_used": list(p.unused), "read_as": self.read_as},
            "trace": self.trace,
            "tool_calls": self.tool_calls,
            "handler_call": self.handler_call,
            "listed": listed,
            "failed": self.failed,             # a tool failed: the reply says so, and holds no answer
            "llm": self.llm_record,            # what the LLM proposed and what router/check.py made of it (or None)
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
