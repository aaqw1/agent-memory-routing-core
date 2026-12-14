"""The golden set: questions with the reading and the answer they must keep.

``packs/<pack>/evals.jsonl`` holds one case per line. A case is one question,
or a short conversation:

    {"q": "show assets on level L4", "intent": "level_inventory", "assets": 8}
    {"turns": [{"q": "assets on level 1", "intent": "level_inventory", "asks": true},
               {"q": "block 37", "intent": "level_inventory", "assets": 5}]}

What a turn may state: ``intent`` (the handler), ``assets`` (how many the
viewer is told to show), ``ids`` (which ones), ``rooms`` (how many rooms the
viewer is told to show), ``has`` (text the reply must
contain), ``lang`` (reply language), ``not_understood`` (the words the agent
must name), ``not_used`` (words it understood but could not use, so it
refused), ``asks`` (a clarifying question is left open).

Cases that must NOT be answered matter as much as the ones that must: a
question whose condition the agent cannot read has ``"intent": "fallback"``.

    python -m agent_core.eval packs/snowdon      # exit 1 when a case fails

Eval replays the same questions before it accepts an approval (see review.py).
"""
from __future__ import annotations

from typing import Any, Callable


def check_turn(result: dict[str, Any], want: dict[str, Any]) -> list[str]:
    reply = result["reply"]
    shown = (reply.get("viewer_action") or {}).get("assets") or []
    got = {
        "rooms": len((reply.get("viewer_action") or {}).get("rooms") or []),
        "intent": reply["intent"],
        "assets": len(shown),
        "ids": sorted(a["id"] for a in shown),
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
        if key in ("ids", "not_understood", "not_used"):
            expected = sorted(expected)
        if got.get(key) != expected:
            problems.append(f"{key}: expected {expected!r}, got {got.get(key)!r}")
    return problems


def run(pack, make_agent: Callable[[], Any]) -> list[str]:
    """Play every case against a fresh agent. Returns one line per failing turn."""
    failures = []
    for number, case in enumerate(pack.evals, 1):
        agent, session = make_agent(), None
        for turn in case.get("turns", [case]):
            result = agent.turn(turn["q"], session)
            session = result["session"]
            for problem in check_turn(result, turn):
                failures.append(f'case {number} "{turn["q"]}": {problem}')
    return failures
