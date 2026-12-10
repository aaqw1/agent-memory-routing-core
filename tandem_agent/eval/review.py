"""Eval: turn chats the agent could not answer into reviewed memory.

1. A turn that ends in fallback is kept in the session as a *candidate*.
2. A person reviews it and says what it means: either
   - a phrasing -> a canonical question (a learned route, used by the Router), or
   - a word -> an existing vocabulary term (a semantic alias, used by Memory).
3. Approval is checked first: the canonical question must route to a real
   handler, and the alias must name a term that exists. Nothing is learned
   automatically and nothing is learned from answer text.
4. Approved items apply at once in this process and export as lines to add to
   the pack in the repository (``routes.jsonl`` / ``vocabulary.json``) by PR.
"""
from __future__ import annotations

import json
import time
from typing import Any

from ..memory.session import new_session
from ..router.rules import decide, parse
from ..text import normalize, tokens

NOT_A_HANDLER = {"fallback", "help", "clarify_level"}
ALIAS_SECTIONS = ("asset_classes", "parameters", "status_values", "manufacturers", "level_aliases")


def record_candidate(session: dict[str, Any], text: str, turn: int) -> None:
    candidates = session.setdefault("candidates", [])
    if not any(c["text"] == text for c in candidates):
        candidates.append({"text": text, "turn": turn, "at": int(time.time())})


def dry_route(pack, question: str) -> str:
    """Which intent a question reaches, with an empty session (no side effects)."""
    norm = normalize(question)
    routed = pack.routes.match(norm)
    if routed:
        norm = normalize(f'{routed[0]["rewrite"]} {pack.routes.carried_words(norm, routed[1])}')
    parsed = parse(question, norm, pack.semantic, pack.meta.get("identifiers", []))
    return decide(parsed, new_session())[0]


def suggest(pack, phrase: str, limit: int = 3) -> list[str]:
    """Closest known questions, to help the reviewer pick a meaning."""
    pool = []
    for lang in ("en", "zh"):
        pool += pack.meta.get("examples", {}).get(lang, [])
    pool += [e["rewrite"] for e in pack.routes.episodes]
    words = tokens(normalize(phrase))
    scored = sorted({q for q in pool}, key=lambda q: -len(words & tokens(normalize(q))))
    return [q for q in scored if words & tokens(normalize(q))][:limit]


def approve_route(pack, session: dict[str, Any], phrase: str, canonical: str) -> dict[str, Any]:
    phrase, canonical = phrase.strip(), canonical.strip()
    if not phrase or not canonical:
        raise ValueError("both the phrasing and its meaning are needed")
    intent = dry_route(pack, canonical)
    if intent in NOT_A_HANDLER:
        raise ValueError(f'"{canonical}" does not reach a handler (it routes to {intent}); rephrase it')
    episode = {"id": f"r{len(pack.routes.episodes) + 1:02d}", "phrases": [phrase], "rewrite": canonical,
               "approved": time.strftime("%Y-%m-%d"), "via": "eval review"}
    pack.routes.episodes.append(episode)
    _drop_candidate(session, phrase)
    return {"kind": "route", "intent": intent, "episode": episode,
            "export": {"file": "routes.jsonl", "line": json.dumps(episode, ensure_ascii=False)}}


def approve_alias(pack, session: dict[str, Any], section: str, canonical: str, alias: str,
                  phrase: str | None = None) -> dict[str, Any]:
    alias = alias.strip().lower()
    vocab = pack.semantic.vocab
    if section not in ALIAS_SECTIONS:
        raise ValueError(f"unknown vocabulary section {section}")
    if not alias:
        raise ValueError("the word is empty")
    if section == "level_aliases":
        if canonical not in pack.semantic.level_names:
            raise ValueError(f"no level named {canonical}")
        vocab.setdefault("level_aliases", {}).setdefault(canonical, []).append(alias)
    else:
        entry = (vocab.get(section) or {}).get(canonical)
        if entry is None:
            raise ValueError(f"no {section} term named {canonical}")
        entry.setdefault("aliases", []).append(alias)
    if phrase:
        _drop_candidate(session, phrase)
    return {"kind": "alias", "section": section, "term": canonical, "alias": alias,
            "export": {"file": "vocabulary.json", "line": f'{section}.{canonical}.aliases += "{alias}"'}}


def vocabulary_terms(pack) -> dict[str, list[str]]:
    vocab = pack.semantic.vocab
    terms = {s: sorted(vocab.get(s) or {}) for s in ALIAS_SECTIONS if s != "level_aliases"}
    terms["level_aliases"] = list(pack.semantic.level_names)
    return terms


def _drop_candidate(session: dict[str, Any], phrase: str) -> None:
    session["candidates"] = [c for c in session.get("candidates", []) if c["text"] != phrase]
