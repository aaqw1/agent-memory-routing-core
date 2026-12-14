"""Injected memory: what a planner is given when no handler matched.

Glossary terms and rules, never facility facts. The planner (see
``llm_planners/``) may answer with one question the rules can read; it gets
no tool and no asset.
"""
from __future__ import annotations

from typing import Any

CORE_KEYS = ("handlers", "glossary", "learned_routes", "known_questions", "session")


def injected_memory(pack, session: dict[str, Any]) -> dict[str, Any]:
    """What a planner would see. Glossary terms and rules, never facility facts."""
    context = pack.domain.planner_context(pack, session)     # the domain's part: its glossary, its session keys
    return {
        "handlers": {name: (pb["rules"][0] if pb["rules"] else "") for name, pb in pack.skill.playbooks.items()},
        "glossary": context.get("glossary", {}),
        **{key: value for key, value in context.items() if key not in CORE_KEYS},
        "learned_routes": [e["rewrite"] for e in pack.routes.episodes],
        # Questions the rules are known to read: what a planner may map a new phrasing onto.
        "known_questions": list(dict.fromkeys(
            [e["rewrite"] for e in pack.routes.episodes]
            + [q for lang in sorted(pack.meta.get("examples", {})) for q in pack.meta["examples"][lang]]
            + list(pack.meta.get("canonical_questions", []))),
        ),
        "session": {k: session.get(k) for k in ("last_intent",) if session.get(k)} | context.get("session", {}),
    }
