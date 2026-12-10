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
from typing import Any

from . import eval as review
from .llm import Planner, injected_memory
from .mcp import snapshot_client
from .memory import ToolCallMemory, new_session
from .pack import Pack
from .router import Handlers, Parsed, decide, is_option_reply, parse
from .text import CJK, normalize


class SkillRefusal(Exception):
    """A handler tried a tool its playbook does not allow."""


class Agent:
    def __init__(self, pack: Pack, tools=None, planner: Planner | None = None,
                 tool_memory: ToolCallMemory | None = None):
        if tools is None:
            if not pack.facility:
                raise ValueError("pack has no facility.json; pass tools= (an MCP client or TandemMcpTools)")
            tools = snapshot_client(pack.facility)
        self.pack = pack
        self.tools = tools
        self.planner = planner
        self.tool_memory = tool_memory or ToolCallMemory()

    def turn(self, text: str, session: dict[str, Any] | None = None) -> dict[str, Any]:
        return _Turn(self, text, copy.deepcopy(session) if session else new_session()).run()

    # JSON in, JSON out: what the browser demo calls -------------------------
    def turn_json(self, text: str, session_json: str = "") -> str:
        return json.dumps(self.turn(text, json.loads(session_json) if session_json else None), ensure_ascii=False)

    def review_json(self, session_json: str = "") -> str:
        session = json.loads(session_json) if session_json else new_session()
        return json.dumps({
            "candidates": [{**c, "suggestions": review.suggest(self.pack, c["text"])}
                           for c in session.get("candidates", [])],
            "terms": review.vocabulary_terms(self.pack),
        }, ensure_ascii=False)

    def approve_json(self, kind: str, payload_json: str, session_json: str = "") -> str:
        session = json.loads(session_json) if session_json else new_session()
        payload = json.loads(payload_json)
        try:
            if kind == "route":
                result = review.approve_route(self.pack, session, payload["phrase"], payload["canonical"])
            else:
                result = review.approve_alias(self.pack, session, payload["section"], payload["term"],
                                              payload["alias"], payload.get("phrase"))
            return json.dumps({"ok": True, **result, "session": session}, ensure_ascii=False)
        except (ValueError, KeyError) as exc:
            return json.dumps({"ok": False, "error": str(exc), "session": session}, ensure_ascii=False)

    def describe_json(self) -> str:
        server = getattr(self.tools, "server_info", None) or getattr(getattr(self.tools, "client", None),
                                                                      "server_info", {})
        tools = getattr(self.tools, "tools", None) or []
        return json.dumps({
            **self.pack.describe(),
            "learned_routes": [{"id": e["id"], "phrases": e["phrases"], "rewrite": e["rewrite"]}
                               for e in self.pack.routes.episodes],
            "playbooks": {n: {"tools": pb["tools"], "rule": pb["rules"][0] if pb["rules"] else ""}
                          for n, pb in self.pack.skill.playbooks.items()},
            "mcp": {"server": server, "tools": [t.get("name") for t in tools]},
            "llm": "configured" if self.planner else "off",
            "examples": self.pack.meta.get("examples", {}),
        }, ensure_ascii=False)


class _Turn(Handlers):
    def __init__(self, agent: Agent, text: str, session: dict[str, Any]):
        self.agent = agent
        self.pack = agent.pack
        self.session = session
        self.text = text.strip()
        self.trace: list[dict[str, Any]] = []
        self.tool_calls: list[dict[str, Any]] = []
        self.playbook: dict[str, Any] | None = None
        self.lang = "zh" if CJK.search(self.text) else "en"

    # ---------------------------------------------------------------- helpers
    def step(self, part: str, layer: str, title: str, detail: Any = None) -> None:
        entry = {"part": part, "layer": layer, "title": title}
        if detail is not None:
            entry["detail"] = detail
        self.trace.append(entry)

    def say(self, en: str, zh: str) -> str:
        return zh if self.lang == "zh" else en

    def label(self, section: str, value: str) -> str:
        return self.pack.semantic.label(section, value, self.lang)

    def tool(self, name: str, **args: Any) -> Any:
        allowed = (self.playbook or {}).get("tools", [])
        if name not in allowed:
            raise SkillRefusal(f"tool {name} is not in this playbook ({', '.join(allowed) or 'none'})")
        log = _exchange_log(self.agent.tools)
        before = log[-1]["seq"] if log else 0
        result, record = self.agent.tool_memory.call(self.agent.tools, name, args)
        self.tool_calls.append(record)
        call = f"{name}({', '.join(f'{k}={v!r}' for k, v in args.items())})"
        if record["cached"]:
            self.step("memory", "tool_calls", f"{call}: reused, {record['rows']} rows",
                      f"cached {record['age_s']} s ago; no MCP call")
            return result
        new = [ex for ex in (log or []) if ex["seq"] > before]
        for ex in new:
            req, res = ex["request"], ex["response"]
            params = req.get("params") or {}
            self.step("mcp", "tools/call", f"{params.get('name')} -> {record['rows'] if params.get('name') == name else '...'}"
                      f" rows, {record['ms']} ms",
                      {"request": json.dumps(req, ensure_ascii=False),
                       "response": _summarize_response(res)})
        if not new:
            self.step("mcp", "tools/call", f"{call} -> {record['rows']} rows, {record['ms']} ms")
        return result

    # ------------------------------------------------------------------- run
    def run(self) -> dict[str, Any]:
        s = self.session
        s["turn"] = int(s.get("turn") or 0) + 1
        norm = normalize(self.text)
        self.step("input", "input", f'"{self.text}"', {"normalized": norm, "language": self.lang})

        forced_levels: list[str] | None = None
        pending = s.get("pending")
        if pending:
            choice = is_option_reply(norm, pending["options"])
            if choice:
                forced_levels = pending["options"] if choice == "*" else [choice]
                self.step("memory", "session", "answers the open question",
                          {"asked": pending["question"], "chose": choice})
                self.text, norm = pending["text"], normalize(pending["text"])
            else:
                self.step("memory", "session", "open question dropped: this message is not one of its options")
            s["pending"] = None

        if forced_levels is None:
            norm = self.learned_rewrite(norm)

        p = self.understand(norm, forced_levels)
        intent, reason = decide(p, s)
        self.trace_session_refs(p, intent)
        self.step("router", "rules", f"handler: {intent}", reason)

        if intent == "fallback":
            p, intent = self.ask_planner(p, intent)

        self.playbook = self.pack.skill.playbook(intent)
        if self.playbook is None:
            self.step("memory", "skill", f"no playbook for {intent}: refused")
            return self.finish(intent, p, text=self.say("This pack has no playbook for that kind of question.",
                                                        "这个 pack 没有处理这类问题的规则。"))
        self.step("memory", "skill", f"playbook {intent}", {"tools": self.playbook["tools"],
                                                             "rules": self.playbook["rules"]})
        try:
            reply = getattr(self, f"do_{intent}")(p)
        except SkillRefusal as exc:
            self.step("memory", "skill", "refused", str(exc))
            reply = {"text": self.say("I stopped: that step is outside this question's playbook.",
                                      "已停止: 这一步超出了该问题的规则范围。")}
        return self.finish(intent, p, **reply)

    def learned_rewrite(self, norm: str) -> str:
        routed = self.pack.routes.match(norm)
        if not routed:
            self.step("router", "learned", "no learned route matched")
            return norm
        episode, phrase, score = routed
        carried = self.pack.routes.carried_words(norm, phrase)
        self.step("router", "learned", f'learned route {episode["id"]}: read as "{episode["rewrite"]}"',
                  {"matched phrase": phrase, "similarity": round(score, 2),
                   **({"kept from your words": carried} if carried else {})})
        return normalize(f'{episode["rewrite"]} {carried}')

    def understand(self, norm: str, forced_levels: list[str] | None) -> Parsed:
        p = parse(self.text, norm, self.pack.semantic, self.pack.meta.get("identifiers", []))
        p.lang = self.lang
        if forced_levels is not None:
            p.levels, p.level_group, p.level_unknown = forced_levels, None, None
            p.hits.append({"kind": "level", "said": "(your choice)", "means": ", ".join(forced_levels)})
        for h in p.hits:
            self.step("memory", "semantic", f'{h["kind"]}: "{h["said"]}" -> {h["means"]}')
        if not p.hits:
            self.step("memory", "semantic", "no facility words recognised")
        return p

    def ask_planner(self, p: Parsed, intent: str) -> tuple[Parsed, str]:
        memory = injected_memory(self.pack, self.session)
        size = {"handlers": len(memory["handlers"]), "vocabulary terms": sum(map(len, memory["vocabulary"].values())),
                "learned routes": len(memory["learned_routes"])}
        planner = self.agent.planner
        if planner is None:
            self.step("llm", "llm", "no handler matched; an LLM would plan here (off in this demo)",
                      {"would inject": size})
            return p, intent
        rewrite = planner.plan(self.text, memory)
        if not rewrite:
            self.step("llm", "llm", "the LLM planner returned nothing", {"injected": size})
            return p, intent
        self.step("llm", "llm", f'LLM planner read it as "{rewrite}"', {"injected": size})
        p2 = self.understand(normalize(rewrite), None)
        intent2, reason = decide(p2, self.session)
        self.step("router", "rules", f"handler: {intent2}", reason + " (after the LLM rewrite)")
        return (p2, intent2) if intent2 != "fallback" else (p, intent)

    def trace_session_refs(self, p: Parsed, intent: str) -> None:
        last = self.session.get("last_assets") or []
        if intent in ("asset_lookup", "asset_param", "asset_location") and not p.ids and last:
            self.step("memory", "session", '"it" -> the asset from the last answer')
        if intent in ("asset_filter", "set_param") and "set" in p.flags and last:
            self.step("memory", "session", f'"them" -> the {len(last)} assets from the last answer')

    def finish(self, intent: str, p: Parsed, text: str, items: list | None = None, options: list | None = None,
               focus: list | None = None, focus_rooms: list | None = None, focus_levels: list | None = None,
               remember: dict | None = None) -> dict[str, Any]:
        s = self.session
        if remember:
            s.update(remember)
            self.step("memory", "session", "remembered for the next turn",
                      {k: (v if not isinstance(v, list) else f"{len(v)} items") for k, v in remember.items()})
        if intent == "fallback":
            review.record_candidate(s, self.text, s["turn"])
            self.step("eval", "eval", "kept as a candidate for review; learned only after a person approves it")
        else:
            s["last_intent"] = intent
        viewer = None
        if focus or focus_rooms or focus_levels:
            viewer = {"type": "search-focus", "isolate": True, "zoomMode": "fit", "assets": focus or [],
                      "rooms": [{"number": r.get("number", ""), "name": r.get("name", ""), "level": r.get("level", "")}
                                for r in (focus_rooms or [])],
                      "levels": focus_levels or []}
            parts = [f"{len(focus)} asset{'s' * (len(focus) != 1)}" if focus else "",
                     f"{len(focus_rooms)} room{'s' * (len(focus_rooms) != 1)}" if focus_rooms else "",
                     f"level {', '.join(focus_levels)}" if focus_levels else ""]
            self.step("answer", "viewer", "viewer action: isolate and fit " + ", ".join(x for x in parts if x))
        return {
            "reply": {"text": text, "items": items or [], "options": options or [], "viewer_action": viewer,
                      "intent": intent},
            "trace": self.trace,
            "tool_calls": self.tool_calls,
            "session": s,
            "memory": {"tool_cache": {"entries": len(self.agent.tool_memory.cache),
                                      "calls": self.agent.tool_memory.calls, "hits": self.agent.tool_memory.hits}},
        }


def _exchange_log(tools) -> list | None:
    if hasattr(tools, "exchanges"):
        return tools.exchanges
    client = getattr(tools, "client", None)
    return getattr(client, "exchanges", None)


def _summarize_response(response: dict[str, Any]) -> str:
    result = response.get("result") or {}
    structured = result.get("structuredContent")
    data = structured.get("result") if isinstance(structured, dict) and "result" in structured else structured
    if isinstance(data, list):
        first = json.dumps(data[0], ensure_ascii=False)[:160] if data else ""
        return f"{len(data)} items" + (f"; first: {first}..." if first else "")
    text = json.dumps(response, ensure_ascii=False)
    return text[:240] + ("..." if len(text) > 240 else "")
