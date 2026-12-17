"""The golden set: questions with the reading and the answer they must keep.

A pack's ``evals.jsonl`` holds one case per line. A case is one question,
or a short conversation:

    {"q": "show assets on level L4", "intent": "level_inventory", "assets": 8}
    {"turns": [{"q": "assets on level 1", "intent": "level_inventory", "asks": true},
               {"q": "block 37", "intent": "level_inventory", "assets": 5}]}

What a turn may state: ``intent`` (the handler), ``has`` (text the reply must
contain), ``lang`` (reply language), ``not_understood`` (the words the agent
must name), ``not_used`` (words it understood but could not use, so it
refused), ``asks`` (a clarifying question is left open), and what the domain
observes in an answer (``Domain.golden_facts``). For buildings: ``assets``
(how many the viewer is told to show), ``ids`` (which ones) and ``rooms``.

Cases that must NOT be answered matter as much as the ones that must: a
question whose condition the agent cannot read has ``"intent": "fallback"``.

    python -m agent_core.eval examples/snowdon/pack     # exit 1 when a case fails

Eval replays the same questions before it accepts an approval (see review.py).
"""
from __future__ import annotations

import json
from typing import Any, Callable


def _in_order(items: list) -> list:
    """A list in a fixed order, so two lists of the same items compare equal; any items, also dicts."""
    try:
        return sorted(items)
    except TypeError:
        return sorted(items, key=lambda item: json.dumps(item, sort_keys=True, default=str))


def check_turn(result: dict[str, Any], want: dict[str, Any],
               facts: Callable[[dict[str, Any]], dict[str, Any]] | None = None) -> list[str]:
    """What ``result`` does not keep of ``want``. ``facts``: the domain's own facts of an answer
    (``pack.domain.golden_facts``). A list is compared in any order."""
    reply = result["reply"]
    got = {
        **(facts(result) if facts else {}),
        "intent": reply["intent"],
        "lang": reply.get("language"),
        "not_understood": sorted(reply.get("not_understood") or []),
        "not_used": sorted(reply.get("not_used") or []),
        "asks": bool(result["session"].get("pending")),
    }
    problems = []
    for key, expected in want.items():
        if key == "q":
            continue
        if key == "has":
            if expected not in reply["text"]:
                problems.append(f'reply does not contain "{expected}"')
            continue
        if key not in got:
            problems.append(f"{key}: not a fact this domain observes in an answer (Domain.golden_facts)")
            continue
        value = got[key]
        if isinstance(value, list) and isinstance(expected, list):
            value, expected = _in_order(value), _in_order(expected)
        if value != expected:
            problems.append(f"{key}: expected {expected!r}, got {value!r}")
    return problems


def run(pack, make_agent: Callable[[], Any]) -> list[str]:
    """Play every case against a fresh agent. Returns one line per failing turn."""
    failures = []
    for number, case in enumerate(pack.evals, 1):
        agent, session = make_agent(), None
        for turn in case.get("turns", [case]):
            result = agent.turn(turn["q"], session)
            session = result["session"]
            for problem in check_turn(result, turn, pack.domain.golden_facts):
                failures.append(f'case {number} "{turn["q"]}": {problem}')
    return failures
