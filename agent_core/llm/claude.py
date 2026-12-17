"""The LLM, backed by a Claude model: one tool call for a question the rules did not read in full.

The model gets the site's words and rules (``memory``) and the handler tools, and calls exactly one
of them, or ``no_tool_fits``. It never answers, and sees no facility data.

Two ways to reach the model:

- ``transport="sdk"`` (default): the official ``anthropic`` package, with
  credentials from the environment (``ANTHROPIC_API_KEY``, or an
  ``ant auth login`` profile). ``pip install anthropic``. The rest of this
  package needs no dependency; only this file does. Strict tool use.
- ``transport="cli"``: the local ``claude`` command, using whatever login it
  already has, with ``--json-schema``. Each call starts a process, so wall
  time says nothing about the model; the model's own time is taken from what
  the command reports.

    from agent_core import Agent, Pack, llm
    agent = Agent(Pack.load("examples/snowdon/pack"), llm=llm.load("claude", model="claude-sonnet-5-5"))

No key is read from or written to any file of this repository.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
import time
from typing import Any

from ..memory.injected import BRIEF


class ClaudePlanner:
    def __init__(self, model: str = "claude-opus-5-5", transport: str = "sdk", timeout: float = 120.0):
        if transport not in ("sdk", "cli"):
            raise ValueError('transport is "sdk" or "cli"')
        self.model, self.transport, self.timeout = model, transport, timeout
        self.calls: list[dict[str, Any]] = []       # question, proposal and model seconds of every call
        self.label = f"{model} (via {transport})"   # how a benchmark names this model
        self._client = None
        if transport == "sdk":
            import anthropic                        # only needed for this transport
            self._client = anthropic.Anthropic()    # credentials come from the environment

    # ------------------------------------------------------------ routing
    def route(self, question: str, memory: dict[str, Any], tools: list[dict[str, Any]]) -> dict[str, Any]:
        """One handler-tool call for the question, or why none fits (see ``route_task``). Never raises for what the
        model says; a failure comes back as {"error": ...}, kept apart from "no tool fits"."""
        system, user, defs = route_task(question, memory, tools)
        started = time.perf_counter()
        try:
            got = self._route_sdk(system, user, defs) if self.transport == "sdk" else self._route_cli(system, user, defs)
        except Exception as exc:        # a failing model is recorded, never taken for "no tool fits"
            got = {"error": f"{type(exc).__name__}: {exc}"}
        got.setdefault("meta", {})
        got["meta"].setdefault("seconds", round(time.perf_counter() - started, 2))
        got["meta"]["model"] = self.model
        self.calls.append({"question": question, **{k: v for k, v in got.items() if k != "meta"}, **got["meta"]})
        return got

    def _route_sdk(self, system: str, user: str, defs: list[dict[str, Any]]) -> dict[str, Any]:
        # Forced tool choice is refused by the newest models: "auto", strict schemas, and a tool for "none".
        response = self._client.messages.create(
            model=self.model, max_tokens=4096, system=[{"type": "text", "text": system,
                                                        "cache_control": {"type": "ephemeral"}}],
            tools=[{**d, "strict": True} for d in defs], tool_choice={"type": "auto"},
            output_config={"effort": "low"}, messages=[{"role": "user", "content": user}])
        meta = {"input_tokens": response.usage.input_tokens, "output_tokens": response.usage.output_tokens,
                "cache_read_tokens": getattr(response.usage, "cache_read_input_tokens", 0) or 0}
        if response.stop_reason == "refusal":
            return {"error": "the model declined", "meta": meta}
        calls = [block for block in response.content if block.type == "tool_use"]
        if len(calls) != 1:
            return {"error": f"{len(calls)} tool calls (one expected)", "meta": meta}
        return {**_proposal(calls[0].name, calls[0].input), "meta": meta}

    def _route_cli(self, system: str, user: str, defs: list[dict[str, Any]]) -> dict[str, Any]:
        schema = {"type": "object", "additionalProperties": False, "required": ["call"], "properties": {"call": {
            "anyOf": [{"type": "object", "additionalProperties": False, "required": ["tool", "arguments"],
                       "properties": {"tool": {"type": "string", "enum": [d["name"]]},
                                      "arguments": d["input_schema"]}} for d in defs]}}}
        listed = "\n\n".join(f'{d["name"]}: {d["description"]}' for d in defs)
        done = subprocess.run(
            ["claude", "-p", "--model", self.model, "--output-format", "json", "--system-prompt", system,
             "--json-schema", json.dumps(schema), "--tools", "", "--no-session-persistence"],
            input=f"Tools:\n{listed}\n\n{user}", capture_output=True, text=True, encoding="utf-8",
            timeout=self.timeout, cwd=tempfile.gettempdir(), shell=False)
        try:
            reply = json.loads(done.stdout)
        except ValueError:
            return {"error": f"the claude command gave no JSON (exit {done.returncode})"}
        meta = {"seconds": float(reply.get("duration_api_ms") or 0) / 1000, "cost_usd": reply.get("total_cost_usd")}
        if done.returncode or reply.get("is_error"):
            return {"error": f"the claude command failed: {str(reply.get('result'))[:120]}", "meta": meta}
        call = (reply.get("structured_output") or {}).get("call")
        if not isinstance(call, dict) or "tool" not in call:
            return {"error": "no structured output", "meta": meta}
        return {**_proposal(call["tool"], call.get("arguments")), "meta": meta}


NO_TOOL = "no_tool_fits"
# {subject}, {arguments} and the hints after it come from the domain (memory["brief"], see memory/injected.py).
ROUTE_SYSTEM = (
    "You route questions about {subject} to the tool that answers them. You see the site's words and rules "
    "below, never its data, and you never answer a question yourself. For every question, call exactly one "
    "tool. Fill in the arguments so that they say all of what the user asked and nothing more: {arguments}. "
    "When no tool can say the whole question (a field, a time, a scope or a comparison the tools do not have), "
    "call " + NO_TOOL + " instead of leaving part of the question out.")


def route_task(question: str, memory: dict[str, Any], tools: list[dict[str, Any]]) -> tuple[str, str, list]:
    """(system, user message, tool definitions) for routing one question. The system part holds only what
    does not change between questions, so it can be cached; the conversation's state goes with the question."""
    brief = {**BRIEF, **(memory.get("brief") or {})}
    defs = [_strict(tool) for tool in tools] + [{
        "name": NO_TOOL, "description": "No tool can express the whole question. Say why.",
        "input_schema": {"type": "object", "additionalProperties": False, "required": ["reason", "detail"],
                         "properties": {"reason": {"type": "string", "enum": [
                             "not_in_data", "not_expressible", "unclear", brief["off_topic"]]},
                                        "detail": {"type": "string"}}}}]
    # known_questions is the list a model that can only pick is given; this model is given the tools instead.
    site = {k: v for k, v in memory.items() if k not in ("session", "version", "known_questions", "brief")}
    system = (ROUTE_SYSTEM.format(subject=brief["subject"], arguments=brief["arguments"])
              + "".join(" " + hint for hint in brief["hints"])
              + "\n\nThis site:\n" + json.dumps(site, ensure_ascii=False, sort_keys=True))
    user = ("Conversation so far: " + json.dumps(memory.get("session") or {}, ensure_ascii=False, sort_keys=True)
            + "\n\nQuestion: " + question)
    return system, user, defs


def _strict(tool: dict[str, Any]) -> dict[str, Any]:
    """A tool definition in the form strict tool use takes: every object closed, no number or size limits
    (the handler tool checks those itself and says what is wrong)."""
    def clean(node: Any) -> Any:
        if isinstance(node, dict):
            return {k: clean(v) for k, v in node.items() if k not in ("minimum", "maximum", "minItems", "maxItems")}
        return [clean(v) for v in node] if isinstance(node, list) else node
    return {"name": tool["name"], "description": tool["description"], "input_schema": clean(tool["input_schema"])}


def _proposal(name: str, args: Any) -> dict[str, Any]:
    if name == NO_TOOL:
        args = args if isinstance(args, dict) else {}
        return {"none": f'{args.get("reason", "")}: {args.get("detail", "")}'.strip(": ")}
    return {"tool": name, "args": args if isinstance(args, dict) else {}}


PLANNER = ClaudePlanner
