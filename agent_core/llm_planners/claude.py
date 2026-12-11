"""A planner for the LLM slot, backed by a Claude model.

It is given exactly the task the Jev planner is given (``jev.py``), so the two
can be compared on the same questions: which of the questions the agent
already knows means the same as this one, or none. A general model could also
write a free rewrite and carry a level or a number into it; that is a
different, riskier use of the slot and is not what this file measures.

Two ways to reach the model:

- ``transport="sdk"`` (default): the official ``anthropic`` package, with
  credentials from the environment (``ANTHROPIC_API_KEY``, or an
  ``ant auth login`` profile). ``pip install anthropic``. The rest of this
  package needs no dependency; only this file does.
- ``transport="cli"``: the local ``claude`` command, using whatever login it
  already has. This is how the benchmark in docs/BENCHMARK.md was run. Each
  call starts a process, so wall time says nothing about the model; the
  model's own time is taken from what the command reports.

    from agent_core import Agent, Pack, llm_planners
    agent = Agent(Pack.load("packs/snowdon"), planner=llm_planners.load("claude", model="claude-sonnet-5-5"))

No key is read from or written to any file of this repository.
"""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
import time
from typing import Any

NONE = "none"
SYSTEM = ("You map a user's question about a building onto one of the questions an assistant already knows. "
          "You never answer the question. Reply with exactly one label from the list and nothing else.")


def task(question: str, memory: dict[str, Any]) -> tuple[str, dict[str, str]]:
    """The prompt and the label -> known question table. The same content the Jev planner sends."""
    known = list(dict.fromkeys(memory.get("known_questions") or memory.get("learned_routes") or []))
    labels = {f"q{i}": text for i, text in enumerate(known, 1)}
    state = {"user_question": question, "vocabulary": memory.get("vocabulary"), "levels": memory.get("levels"),
             "session": memory.get("session")}
    lines = [f"{label}: {text}" for label, text in labels.items()]
    lines.append(f"{NONE}: None of the listed questions asks for the same thing. Also choose this when the user "
                 "question has a condition, a number, a place or a negation that the listed question lacks.")
    prompt = ("Decide which known question means exactly the same as user_question.\n\n"
              + json.dumps(state, ensure_ascii=False) + "\n\nKnown questions:\n" + "\n".join(lines)
              + "\n\nReply with one label only.")
    return prompt, labels


class ClaudePlanner:
    def __init__(self, model: str = "claude-opus-5-5", transport: str = "sdk", timeout: float = 120.0):
        if transport not in ("sdk", "cli"):
            raise ValueError('transport is "sdk" or "cli"')
        self.model, self.transport, self.timeout = model, transport, timeout
        self.calls: list[dict[str, Any]] = []       # question, choice and model seconds of every call
        self.label = f"{model} (via {transport})"   # how a benchmark names this planner
        self._client = None
        if transport == "sdk":
            import anthropic                        # only needed for this transport
            self._client = anthropic.Anthropic()    # credentials come from the environment

    def plan(self, question: str, memory: dict[str, Any]) -> str | None:
        prompt, labels = task(question, memory)
        if not labels:
            return None
        text, seconds = self._sdk(prompt) if self.transport == "sdk" else self._cli(prompt)
        found = re.search(r"\b(q\d+|none)\b", text.strip().lower())
        label = found.group(1) if found else ""
        self.calls.append({"question": question, "choice": labels.get(label), "seconds": round(seconds, 2)})
        if label != NONE and label not in labels:
            raise ValueError(f"the model answered outside the list: {text[:80]!r}")
        return labels.get(label)

    def _sdk(self, prompt: str) -> tuple[str, float]:
        started = time.perf_counter()
        response = self._client.messages.create(
            model=self.model, max_tokens=1024, system=SYSTEM,
            output_config={"effort": "low"},        # a one-label answer; thinking stays adaptive
            messages=[{"role": "user", "content": prompt}])
        if response.stop_reason == "refusal":
            return NONE, time.perf_counter() - started
        text = "".join(block.text for block in response.content if block.type == "text")
        return text, time.perf_counter() - started

    def _cli(self, prompt: str) -> tuple[str, float]:
        # Run outside the repository, so the command loads no project instructions, and with no tools.
        done = subprocess.run(
            ["claude", "-p", "--model", self.model, "--output-format", "json", "--system-prompt", SYSTEM,
             "--tools", "", "--no-session-persistence"],
            input=prompt, capture_output=True, text=True, encoding="utf-8", timeout=self.timeout,
            cwd=tempfile.gettempdir(), shell=False)
        try:
            reply = json.loads(done.stdout)
        except ValueError as error:
            raise RuntimeError(f"the claude command gave no JSON (exit {done.returncode})") from error
        if reply.get("is_error"):
            raise RuntimeError(f"the claude command reported an error: {str(reply.get('result'))[:120]}")
        return str(reply.get("result") or ""), float(reply.get("duration_api_ms") or 0) / 1000


PLANNER = ClaudePlanner
