"""The rules as a check on an LLM's call.

Rules first: when the rules read every word, a handler answers and no LLM is asked. When they do not,
the LLM is asked for one handler-tool call (a tool and its arguments), or to say that no tool fits. ``decide``
compares that call with what the rules did read, and says what the agent does.

    outcome = before_llm(pack, reading, norm)       # rows 11, 13, 10: no call can change these
    outcome = decide(pack, reading, norm, session, lang, proposal)

``proposal`` is what the LLM said:

- ``{"tool": ..., "args": {...}}``  a call, in the LLM's own form (a handler tool's arguments; "them" names no keys)
- ``{"question": "..."}``           one of the questions the agent already knows, for a model that can only
                                    pick from a list (Jev); ``known_question_call`` reads it into the call
- ``{"none": "..."}``               no tool fits, and why
- ``{"error": "..."}``              the model failed, timed out, or gave no usable answer

The rows, checked in this order (the numbers are the plan's). Rows 1 to 3 are reached only when a
benchmark asks the LLM about every question (``scripts/bench_router.py --every-question``):

11  "it", "them" or "there" with nothing to point at: ask what is meant, never let the LLM guess.
13  a scope or target word in a question the rules did not read in full ("except", "who"): refuse.
    Exclusion is not built.
10  a known gap: say so.
 1  the rules read every word, and the call means the same: answer, checked.
 2  the rules read every word, and the call means something else: ask which was meant.
 3  the rules read every word, and the LLM gave no call: answer as the rules read it.
 6  the rules read part of it, and the call drops or changes what they read, leaves out a number of
    the question, or adds nothing (it only leaves out the words that were not understood): refuse.
 4  the rules read part of it, and the call keeps all of that and adds a condition: confirm first.
    A call that only puts every match in an order is answered, with the unread words named. A negation
    the rules did not read is never answered without a confirmation: no check can tell its direction.
 5  the rules read every word but no handler combines them; the call keeps them all: as row 4.
 7  the rules read part of it, or nothing, and no tool fits: refuse.
 8  the rules read nothing, and the call keeps every number of the question: confirm first.
 9  the rules read nothing, and the call leaves out a number: refuse.
12  the rules cannot read it, and the LLM failed: refuse.

What no check can tell is whether a condition the LLM added is what the user's words meant. That is
why such calls are confirmed (rows 4, 5 and 8), and why every one of them goes to Eval.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..text import CJK, normalize
from .route import Reading, read

ANSWER = "answer"            # the rules' answer
CHECKED = "answer_checked"   # the rules' answer, and the LLM read it the same way
LLM = "answer_llm"           # the LLM's call, answered with the words that were not read named
CONFIRM = "confirm"          # ask "did you mean ...?" with the LLM's call
CHOOSE = "choose"            # ask which of two readings was meant
REFUSE = "refuse"
ASK = "ask_referent"         # ask what "it", "them" or "there" means
GAP = "known_gap"

DIGITS = re.compile(r"[0-9]+")


@dataclass
class Outcome:
    row: int
    action: str
    reason: str
    call: dict[str, Any] | None = None          # the LLM's call, as the handler tool takes it
    rules_call: dict[str, Any] | None = None    # the rules' reading as a call, when there is one
    added: list[str] = field(default_factory=list)      # what the LLM's call adds to what the rules read

    def as_dict(self) -> dict[str, Any]:
        return {"row": self.row, "action": self.action, "reason": self.reason, "call": self.call,
                "rules_call": self.rules_call, "added": self.added}


def decide(pack, reading: Reading, norm: str, session: dict[str, Any], lang: str,
           proposal: dict[str, Any]) -> Outcome:
    """What the agent does with the rules' ``reading`` of ``norm`` and an LLM's ``proposal``."""
    domain, p = pack.domain, reading.parsed
    first = before_llm(pack, reading, norm)
    if first is not None:
        return first

    rules_call = None
    if reading.intent != "fallback":
        rules_call = domain.handler_call(reading, reading.intent, session, lang)
    elif p.partial:
        rules_call = domain.handler_call(reading, p.partial, session, lang)

    call, fault = None, ""
    if "tool" in proposal:
        try:
            call = domain.call_from_plan(proposal["tool"], proposal.get("args") or {}, session, lang)
            theirs = domain.call_facts(pack, call["tool"], call["args"])
        except LookupError as exc:          # "them" with no earlier list
            if reading.intent == "fallback":
                return Outcome(11, ASK, str(exc))
            call, fault = None, f"the LLM's call cannot run: {exc}"     # the rules read every word: row 3
        except ValueError as exc:           # a call no handler tool can run
            call, fault = None, f"the LLM's call cannot run: {exc}"
    no_call = fault or ("the model failed: " + str(proposal["error"]) if "error" in proposal
                        else "no tool fits" + (f': {proposal["none"]}' if proposal.get("none") else ""))

    # The rules read every word.
    if reading.intent != "fallback":
        if rules_call is None:
            return Outcome(3, ANSWER, f"the router answers {reading.intent} itself")
        if call is None:
            return Outcome(3, ANSWER, no_call, rules_call=rules_call)
        ours = domain.call_facts(pack, rules_call["tool"], rules_call["args"])
        if _meaning(ours) == _meaning(theirs):
            return Outcome(1, CHECKED, "the LLM read it the same way", call, rules_call)
        return Outcome(2, CHOOSE, "the LLM read it differently: " + _differ(ours, theirs), call, rules_call)

    understood = bool(p.said)
    if call is None:
        failed = fault or "error" in proposal
        return Outcome(12 if failed else 7, REFUSE, no_call, rules_call=rules_call)
    lost = sorted(set(DIGITS.findall(norm)) - domain.call_numbers(call["args"]))
    if not understood:
        if lost:
            return Outcome(9, REFUSE, f"it leaves out the number {', '.join(lost)}", call)
        return Outcome(8, CONFIRM, "the rules read none of it", call, added=_facts(theirs))

    row = 5 if p.blocked == "unused" else 4
    if (gone := domain.call_missing(pack, p, theirs)):
        return Outcome(6, REFUSE, f"it drops or changes what the rules read ({', '.join(gone)})", call, rules_call)
    if lost:
        return Outcome(6, REFUSE, f"it leaves out the number {', '.join(lost)}", call, rules_call)
    ours = domain.call_facts(pack, rules_call["tool"], rules_call["args"]) if rules_call else frozenset()
    added = _facts(theirs - ours)
    if row == 4 and not added:
        return Outcome(6, REFUSE, "it adds nothing: it only leaves out the words that were not understood",
                       call, rules_call)
    # A negation the rules did not read is never answered without a confirmation, and the condition next to
    # it may be the inverse ("health not above 50" read as "> 50"). A ranking that shows only the top few
    # changes which items are shown, and its direction is the LLM's guess: confirmed too.
    negation = pack.languages.has_negation(norm) and not p.negation_read
    # "the three ...": a count in words the rules did not read (count_words). Showing every match would drop it.
    counted = _words_in(pack, "count_words", " ".join(p.unknown or p.unused))
    if added and all(fact.split(" ")[0] in ("sort", "limit") for fact in added) and not negation \
            and not counted and ("limit", "all") in theirs:
        return Outcome(row, LLM, "it adds only an order: every match is still shown", call, rules_call, added)
    return Outcome(row, CONFIRM, "it adds " + "; ".join(added) if added else "it uses every word the rules read",
                   call, rules_call, added)


def before_llm(pack, reading: Reading, norm: str) -> Outcome | None:
    """Rows 11, 13 and 10: what happens whatever an LLM would say, so it need not be asked. None: ask it."""
    p = reading.parsed
    if p.blocked == "referent" or "no_place" in p.flags:
        return Outcome(11, ASK, "nothing for it, them or there to point at")
    scope = scope_words(pack, norm) if reading.intent == "fallback" else []
    if scope:
        return Outcome(13, REFUSE, f'"{", ".join(scope)}" says which ones to leave out or who: not built yet')
    if reading.intent == "known_gap" or p.gap:
        return Outcome(10, GAP, "a known gap")
    return None


def known_question_call(pack, text: str, session: dict[str, Any], lang: str) -> dict[str, Any]:
    """A pick from the known questions (``{"question": text}``) as the call the rules read it into. A pick
    the rules cannot read, or that no handler tool answers, is a failed answer: an error, not "no tool fits"."""
    reading = read(pack, normalize(text), session)
    call = pack.domain.handler_call(reading, reading.intent, session, lang) if reading.intent != "fallback" else None
    if call is None:
        return {"error": f'the known question "{text}" is not one a handler tool answers'}
    return pack.domain.plan_form(call, session)


def scope_words(pack, norm: str) -> list[str]:
    """The scope or target words ("except", "other than", "who"; ``scope_words`` in each locale) in a
    question. Matched on the whole question: the words the rules did not read come back in pieces."""
    return _words_in(pack, "scope_words", norm)


def _words_in(pack, key: str, text: str) -> list[str]:
    """The words of a locale list (``key``) that ``text`` holds: whole words, or anywhere for Chinese."""
    padded = f" {text} "
    return sorted(w for w in pack.languages.words(key)
                  if (CJK.match(w) and w in text) or (not CJK.match(w) and f" {w} " in padded))


def _meaning(facts: frozenset) -> frozenset:
    """What a call asks, without how the handler would show it (the "intent" fact)."""
    return frozenset(fact for fact in facts if fact[0] != "intent")


def _facts(facts: frozenset) -> list[str]:
    return sorted(" ".join(str(part) for part in fact) for fact in facts if fact[0] not in ("intent", "kind"))


def _differ(ours: frozenset, theirs: frozenset) -> str:
    only_ours, only_theirs = _facts(ours - theirs), _facts(theirs - ours)
    return f'rules {"; ".join(only_ours) or "-"} / LLM {"; ".join(only_theirs) or "-"}'
