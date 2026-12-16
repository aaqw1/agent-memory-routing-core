"""Injected memory: what the LLM is given when the rules did not read every word.

The site's words and rules, the playbooks and the state of the conversation; never facility facts
(no asset, no value, no key). The LLM gives back one tool call, and ``router/check.py`` checks it.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from ..text import normalize

# How the LLM is told what the site is about (``Domain.llm_brief``); these are the words of a domain that says
# nothing of its own. ``subject``: what the questions are about. ``arguments``: what a tool call must keep of
# the question. ``hints``: sentences added to the instructions. ``off_topic``: the reason a model gives for a
# question about something else. ``pick_state``: what a model that can only pick is shown, as
# {its name for it: the key of this memory}.
BRIEF: dict[str, Any] = {"subject": "one site", "arguments": "every number, condition and negation", "hints": [],
                         "off_topic": "not_about_this_site", "pick_state": {}}


def routed_memory(pack, session: dict[str, Any]) -> dict[str, Any]:
    """What the LLM sees. ``version`` names the site part a model that calls tools is given, so a recorded
    run says which memory it had. ``known_questions`` is for a model that can only pick from a list (Jev):
    the questions the rules are known to read. ``brief`` is how the domain words the instructions
    (``BRIEF``); like the instructions themselves, it is not part of the version."""
    context = pack.domain.router_context(pack, session)
    site = {"handlers": {name: (pb["rules"][0] if pb["rules"] else "") for name, pb in pack.skill.playbooks.items()},
            **{key: value for key, value in context.items() if key != "session"},
            # Phrasings a person taught in Eval, and what each one means here ("what needs replacing soon").
            "learned_phrasings": [{"phrases": e["phrases"], "means": e["rewrite"]} for e in pack.routes.episodes]}
    version = hashlib.sha256(json.dumps(site, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:12]
    # A known question that names an asset ("where is HRU409") is facility data: it is left out.
    names_one = [re.compile(i["pattern"]) for i in pack.meta.get("identifiers", []) if i.get("pattern")]
    known = [q for q in dict.fromkeys([e["rewrite"] for e in pack.routes.episodes]
                                      + [q for lang in sorted(pack.meta.get("examples", {}))
                                         for q in pack.meta["examples"][lang]]
                                      + list(pack.meta.get("canonical_questions", [])))
             if not any(pattern.search(normalize(q)) for pattern in names_one)]
    return {**site, "known_questions": known, "session": context.get("session", {}), "version": version,
            "brief": {**BRIEF, **pack.domain.llm_brief(pack)}}


injected_memory = routed_memory     # the older name: there is one memory, for the one LLM role
