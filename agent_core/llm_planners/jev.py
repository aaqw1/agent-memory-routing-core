"""A planner for the LLM slot, backed by Jev (TypeSafe): a model that answers typed questions.

Jev does not write text. It is given a state and a question with a closed set
of choices, and returns one of them. That fits this slot well: when the rules
cannot read a question, Jev is asked which of the questions the agent already
knows means the same, or "none". It cannot invent a condition, because it can
only pick from the list.

    export TYPESAFE_API_KEY=...            # never in the repository
    from agent_core import Agent, Pack, llm_planners
    agent = Agent(Pack.load("packs/snowdon"), planner=llm_planners.load("jev"))

What it returns still passes every check a rewrite passes (``route.rewrite_fault``):
a choice that drops a condition or a number of the question is not used.

Limit: the choices are whole questions, so Jev cannot carry a new level, room
or number into the rewrite. A question that needs one stays refused.

Any other model works the same way: implement ``plan(question, memory)`` and
return one question or None (see ``__init__.py`` in this folder).
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any

API_URL = "https://api.typesafe.ai/v1/systemone"
DEFAULT_MODEL = "jev-latest"
NONE = "none"


def ask(state: dict[str, Any], questions: dict[str, Any], api_key: str, model: str, timeout: float,
        attempts: int = 3) -> dict[str, Any]:
    """One typed request. Returns the ``answers`` object; raises on any failure (never a silent default)."""
    body = json.dumps({"state": json.dumps(state, ensure_ascii=False), "model": model, "questions": questions}).encode()
    request = urllib.request.Request(API_URL, data=body, method="POST", headers={
        "Authorization": f"Bearer {api_key}", "Content-Type": "application/json", "User-Agent": "agent-core"})
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8")).get("answers") or {}
        except urllib.error.HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504) or attempt + 1 == attempts:
                raise RuntimeError(f"Jev returned HTTP {error.code}") from error
        except (urllib.error.URLError, TimeoutError) as error:
            if attempt + 1 == attempts:
                raise RuntimeError(f"Jev could not be reached: {error}") from error
        time.sleep(0.5 * (attempt + 1))
    raise RuntimeError("Jev gave no answer")


class JevPlanner:
    def __init__(self, api_key: str | None = None, model: str | None = None, timeout: float = 30.0):
        self.api_key = api_key or os.environ.get("TYPESAFE_API_KEY", "").strip()
        if not self.api_key:
            raise ValueError("JevPlanner needs TYPESAFE_API_KEY (an environment variable, never a file in the repo)")
        self.model = model or os.environ.get("TYPESAFE_MODEL", "").strip() or DEFAULT_MODEL
        self.timeout = timeout
        self.calls: list[dict[str, Any]] = []       # question, choice and seconds of every call, for a benchmark
        self.label = f"Jev ({self.model})"          # how a benchmark names this planner

    def plan(self, question: str, memory: dict[str, Any]) -> str | None:
        known = list(dict.fromkeys(memory.get("known_questions") or memory.get("learned_routes") or []))
        if not known:
            return None
        criteria = {f"q{i}": text for i, text in enumerate(known, 1)}
        criteria[NONE] = ("None of the listed questions asks for the same thing. Also choose this when the user "
                          "question has a condition, a number, a place or a negation that the listed question lacks.")
        state = {"task": "Decide which known question means exactly the same as the user question. Do not answer it.",
                 "user_question": question, "vocabulary": memory.get("vocabulary"), "levels": memory.get("levels"),
                 "session": memory.get("session")}
        started = time.perf_counter()
        answers = ask(state, {"same_as": {
            "type": "choice",
            "instructions": "Select the one known question that asks for exactly the same thing as user_question.",
            "criteria": criteria}}, self.api_key, self.model, self.timeout)
        choice = (answers.get("same_as") or {}).get("choice")
        self.calls.append({"question": question, "choice": criteria.get(choice, choice) if choice != NONE else None,
                           "seconds": round(time.perf_counter() - started, 2)})
        if choice not in criteria:
            raise ValueError(f"Jev chose outside the list: {choice!r}")
        return None if choice == NONE else criteria[choice]


PLANNER = JevPlanner
