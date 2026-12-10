"""Eval: turn chats the agent could not answer into reviewed memory.

1. A turn that ends in fallback is kept as a *candidate*, with the words that
   were not understood. The queue belongs to the agent, not to one chat.
2. A person reviews it and says what it means: either
   - a phrasing -> a canonical question (a learned route, used by the Router), or
   - a word -> an existing vocabulary term (a semantic alias, used by Memory).
3. An approval is checked before it is learned (``approve_route`` /
   ``approve_alias``). It is refused when
   - the meaning does not reach a real handler,
   - the taught phrasing would not actually be read that way afterwards
     (no content words, or an earlier route claims them),
   - every word of the phrasing is already understood (a route would then
     override known words wherever they appear),
   - the word already means something else, or any part of it is already read
     as something (a filler, a negation, a ranking, a unit, a level, an id),
   - any question of the pack's golden set (``evals.jsonl`` + examples) would
     be read differently than before. One approval must not move another answer.
4. Nothing is learned automatically and nothing is learned from answer text.
5. An approved item applies at once in this process, so the reviewer can try
   it, and exports as the exact change to make in the pack. It becomes
   permanent only when that change is merged into the pack's repository.
"""
from __future__ import annotations

import copy
import json
import re
import time
from typing import Any

from ..memory.session import new_session
from ..router.route import Reading, read
from ..router.rules import parse
from ..text import CJK, normalize, tokens

NOT_A_HANDLER = {"fallback", "help", "clarify_level"}
ALIAS_SECTIONS = ("asset_classes", "parameters", "status_values", "manufacturers", "level_aliases")


def reading(pack, question: str) -> Reading:
    """How a question is read on its own: empty session, no tools, no side effects."""
    return read(pack, normalize(question), new_session())


def dry_route(pack, question: str) -> str:
    return reading(pack, question).intent


def now_answered(pack, question: str) -> bool:
    return reading(pack, question).intent not in NOT_A_HANDLER


def golden_questions(pack) -> list[str]:
    """Every question whose reading must not move: the pack's examples and its eval cases."""
    questions = [q for lang in sorted(pack.meta.get("examples", {})) for q in pack.meta["examples"][lang]]
    for case in pack.evals:
        questions += [turn["q"] for turn in case.get("turns", [case])]
    return list(dict.fromkeys(questions))


def _readings(pack) -> dict[str, tuple]:
    return {q: reading(pack, q).signature() for q in golden_questions(pack)}


def _unchanged(pack, before: dict[str, tuple]) -> None:
    after = _readings(pack)
    moved = [q for q in before if after[q] != before[q]]
    if moved:
        shown = "; ".join(f'"{q}"' for q in moved[:3])
        raise ValueError(f"refused: it would change how {len(moved)} existing question(s) of the golden set are read: "
                         f"{shown}. If that is intended, change the golden set (evals.jsonl) in the same pull request.")


def suggest(pack, phrase: str, limit: int = 3) -> list[str]:
    """Closest known questions, to help the reviewer pick a meaning."""
    skip = pack.languages.fillers
    pool = [q for lang in sorted(pack.meta.get("examples", {})) for q in pack.meta["examples"][lang]]
    pool += [e["rewrite"] for e in pack.routes.episodes]
    words = tokens(normalize(phrase), skip)
    scored = sorted(dict.fromkeys(pool), key=lambda q: -len(words & tokens(normalize(q), skip)))
    return [q for q in scored if words & tokens(normalize(q), skip)][:limit]


def approve_route(pack, phrase: str, canonical: str, reviewer: str = "") -> dict[str, Any]:
    phrase, canonical = phrase.strip(), canonical.strip()
    if not phrase or not canonical:
        raise ValueError("both the phrasing and its meaning are needed")
    target = reading(pack, canonical)
    if target.intent in NOT_A_HANDLER:
        why = f'not understood: {", ".join(target.parsed.unknown)}' if target.parsed.unknown else f"it routes to {target.intent}"
        raise ValueError(f'"{canonical}" does not reach a handler ({why}); rephrase the meaning')
    current = reading(pack, phrase)
    if current.intent not in NOT_A_HANDLER and current.signature() != target.signature():
        raise ValueError(f'"{phrase}" is already answered (as {current.intent}); a route may only teach a question '
                         "the agent cannot answer yet")
    if current.intent in NOT_A_HANDLER and not current.parsed.unknown:
        # Nothing in it is new: it is refused today for another reason (a condition that cannot be
        # combined, a pronoun with nothing to point at). A route would hide that reason, and would
        # then rewrite these known words inside every other question that contains them.
        raise ValueError(f'every word of "{phrase}" is already understood; a route may only teach a phrasing '
                         "with at least one word the agent does not know")
    compact = re.sub(r"\s+", "", normalize(phrase))
    if (len(compact) < 4) if CJK.search(compact) else (len(pack.routes.content(normalize(phrase))) < 2):
        # One word taught as a whole question is rewritten inside every question that contains it:
        # "purple" -> "list assets" would make "purple" vanish from "purple assets on L4".
        raise ValueError(f'"{phrase}" is too short to be a phrasing; a single word is taught as a word '
                         "(an alias of an existing term), not as a route")
    before = _readings(pack)
    episode = {"id": pack.routes.next_id(), "phrases": [phrase], "rewrite": canonical,
               "approved": time.strftime("%Y-%m-%d"), "via": "eval review"}
    if reviewer:
        episode["by"] = reviewer
    pack.routes.add(episode)
    try:
        learned = reading(pack, phrase)
        if (learned.route or {}).get("id") != episode["id"]:
            claimed = (learned.route or {}).get("id")
            raise ValueError("refused: it would never be used: " + (
                f"route {claimed} already claims these words" if claimed
                else "the phrasing has no content words of its own" if not pack.routes.content(normalize(phrase))
                else "; ".join(learned.notes) or "the phrasing does not match itself"))
        if learned.signature() != target.signature():
            raise ValueError(f'refused: "{phrase}" would be read as {learned.intent}, not as "{canonical}"')
        _unchanged(pack, before)
    except Exception:           # whatever went wrong, nothing half-learned stays behind
        pack.routes.remove(episode)
        raise
    return {"kind": "route", "intent": target.intent, "episode": episode,
            "export": {"file": "routes.jsonl", "change": "append this line",
                       "line": json.dumps(episode, ensure_ascii=False)}}


def approve_alias(pack, section: str, canonical: str, alias: str, reviewer: str = "") -> dict[str, Any]:
    alias = normalize(alias)
    vocab, langs = pack.semantic.vocab, pack.languages
    if section not in ALIAS_SECTIONS:
        raise ValueError(f"unknown vocabulary section {section}")
    if not alias:
        raise ValueError("the word is empty")
    if len(alias) < 2 and not CJK.search(alias):
        raise ValueError(f'"{alias}" is too short to be a word')
    if not re.search(r"[a-z]", alias) and not CJK.search(alias):
        raise ValueError(f'"{alias}" has no letters; a number or a symbol cannot be a word (it would capture '
                         "the numbers of other questions)")
    if (role := langs.reserved(alias) or pack.semantic.reserved(alias)):
        raise ValueError(f'"{alias}" is {role}; it cannot carry a meaning of its own')
    if (taken := pack.semantic.taken_by(alias)):
        raise ValueError(f'"{alias}" already means {taken}')
    as_read = parse(alias, pack)
    if as_read.hits:
        first = as_read.hits[0]
        raise ValueError(f'"{first["said"]}" in "{alias}" is already read as {first["kind"]} ({first["means"]}); '
                         "teach only the word that is new")
    if as_read.flags:
        raise ValueError(f'part of "{alias}" is already a word the agent uses ({", ".join(sorted(as_read.flags))}); '
                         "teach only the word that is new")
    if not as_read.unknown:
        raise ValueError(f'every word of "{alias}" is already understood; there is nothing new to teach')
    snapshot = copy.deepcopy(vocab)
    if section == "level_aliases":
        if canonical not in pack.semantic.level_names:
            raise ValueError(f"no level named {canonical}")
        target = vocab.setdefault("level_aliases", {}).setdefault(canonical, [])
        path = ["level_aliases", canonical]
    else:
        entry = (vocab.get(section) or {}).get(canonical)
        if entry is None:
            raise ValueError(f"no {section} term named {canonical}")
        target = entry.setdefault("aliases", [])
        path = [section, canonical, "aliases"]
    try:
        before = _readings(pack)
        target.append(alias)
        _unchanged(pack, before)
    except Exception:           # put the vocabulary back exactly as it was, empty lists included
        vocab.clear()
        vocab.update(snapshot)
        raise
    return {"kind": "alias", "section": section, "term": canonical, "alias": alias,
            "export": {"file": "vocabulary.json", "change": "add to this list", "path": path, "value": alias,
                       "line": f'{" > ".join(path)}: add {json.dumps(alias, ensure_ascii=False)}'
                               + (f"  (approved by {reviewer})" if reviewer else "")}}


def vocabulary_terms(pack) -> dict[str, list[str]]:
    vocab = pack.semantic.vocab
    terms = {s: sorted(vocab.get(s) or {}) for s in ALIAS_SECTIONS if s != "level_aliases"}
    terms["level_aliases"] = list(pack.semantic.level_names)
    return terms
