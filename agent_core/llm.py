"""The LLM slot: where a question goes when no handler matches.

Off by default, and off in the demo. A planner gets the question plus the
injected memory (playbooks, vocabulary terms, learned routes, session slots)
and may return ONE canonical question for the router to try again. It never
answers, never calls tools, and its rewrite still has to reach a handler.

    class MyPlanner:
        def plan(self, question: str, memory: dict) -> str | None:
            ...  # call your model; return e.g. "assets on L4" or None

    agent = Agent(pack, planner=MyPlanner())
"""
from __future__ import annotations

from typing import Any, Protocol


class Planner(Protocol):
    def plan(self, question: str, memory: dict[str, Any]) -> str | None: ...


def injected_memory(pack, session: dict[str, Any]) -> dict[str, Any]:
    """What a planner would see. Vocabulary terms and rules, never facility facts."""
    vocab = pack.semantic.vocab
    return {
        "handlers": {name: (pb["rules"][0] if pb["rules"] else "") for name, pb in pack.skill.playbooks.items()},
        "vocabulary": {section: sorted(vocab[section]) for section in
                       ("asset_classes", "parameters", "status_values", "manufacturers") if vocab.get(section)},
        "levels": list(pack.semantic.level_names),
        "learned_routes": [e["rewrite"] for e in pack.routes.episodes],
        # Questions the rules are known to read: what a planner may map a new phrasing onto.
        "known_questions": list(dict.fromkeys(
            [e["rewrite"] for e in pack.routes.episodes]
            + [q for lang in sorted(pack.meta.get("examples", {})) for q in pack.meta["examples"][lang]]
            + list(pack.meta.get("canonical_questions", []))),
        ),
        "session": {k: session.get(k) for k in ("last_intent", "last_level") if session.get(k)}
                   | {"last_assets": len(session.get("last_assets") or [])},
    }
