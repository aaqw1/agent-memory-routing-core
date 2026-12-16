"""Read a question: learned routes first, then rules. No tools, no side effects.

The agent uses ``read`` for every turn, and Eval uses the same function to
check an approval before it is learned, so what is checked is what will run.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..text import normalize
from .rules import Parsed, decide, parse


@dataclass
class Reading:
    norm: str                       # the question as the rules read it (after any learned rewrite)
    parsed: Parsed
    intent: str
    reason: str
    route: dict[str, Any] | None = None     # the learned route that was applied
    notes: list[str] = field(default_factory=list)   # learned routes that matched but were not applied

    def signature(self, intent: str | None = None) -> tuple:
        """How the question was read, as plain values: equal signatures give equal answers."""
        p = self.parsed
        group = p.level_group or {}
        return (intent or self.intent, tuple(p.ids), p.klass, p.param, p.status, p.manufacturer, tuple(p.levels),
                group.get("group"), tuple(group.get("members") or ()), p.level_unknown, p.room_ref, p.threshold,
                p.sort, p.limit, (p.gap or {}).get("id"),
                tuple(sorted(p.flags & {"where", "count", "set", "one", "every", "same", "level_apart", "levels"})))



def dropped(mine: Parsed, theirs: Parsed) -> str:
    """What ``mine`` understood and ``theirs`` no longer says, or says differently; "" when nothing is lost.

    The same test for everything that puts other words in place of a question:
    a learned route, an approval in Eval.
    """
    for name in ("klass", "param", "status", "manufacturer", "room_ref", "threshold", "sort", "limit", "level_unknown"):
        if getattr(mine, name) is not None and getattr(mine, name) != getattr(theirs, name):
            return f"it changes or drops what the question said ({name})"
    if (mine.ids and set(mine.ids) != set(theirs.ids)) or (mine.levels and set(mine.levels) != set(theirs.levels)):
        return "it changes which assets or levels the question named"
    if (mine.level_group or {}).get("group") not in (None, (theirs.level_group or {}).get("group")):
        return "it drops the level the question named"
    if not (mine.flags & {"set", "one"}) <= theirs.flags:
        return "it drops the reference to the earlier answer"
    if "levels" in mine.slots() and not (theirs.has_level or "levels" in theirs.slots()):
        return "the question is about levels and it is not"
    return ""


def read(pack, norm: str, session: dict[str, Any], forced: dict[str, Any] | None = None) -> Reading:
    """``forced`` carries the answer to an open question, as the domain's ``answer_to`` returned it.

    A forced reading skips learned routes: ``norm`` is then the text that was
    already routed when the question was asked.
    """
    route, notes = None, []
    if forced is None:
        as_asked = parse(norm, pack)
        for episode, phrase, before, after in pack.routes.candidates(norm):
            carried = f"{before} {after}".strip()
            if pack.languages.has_negation(carried):
                notes.append(f'{episode["id"]} ("{phrase}") not applied: "{carried}" contains a negation '
                             "the route was not taught with")
                continue
            clash = sorted((parse(normalize(episode["rewrite"]), pack).slots() & parse(carried, pack).slots())
                           - {"set", "one"}) if carried else []
            if clash:
                # "top floor equipment on L3": the route already says which level. Adding L3 to it would
                # answer for both. The question is read as it was asked instead.
                notes.append(f'{episode["id"]} ("{phrase}") not applied: it already sets {", ".join(clash)}, '
                             f'and "{carried}" sets that too')
                continue
            if after.split(" ")[0] in pack.languages.words("range_words") | pack.languages.words("phrase_goes_on"):
                # "what is down to 3 years": the words go on ("down to"), so they are not the phrasing.
                notes.append(f'{episode["id"]} ("{phrase}") not applied: "{after.split(" ")[0]}" continues it')
                continue
            rewritten = normalize(f'{before} {episode["rewrite"]} {after}')
            instead = parse(rewritten, pack)
            if (fault := dropped(as_asked, instead)):
                notes.append(f'{episode["id"]} ("{phrase}") not applied: {fault}')
                continue
            unknown = instead.unknown
            if unknown:
                notes.append(f'{episode["id"]} ("{phrase}") not applied: it does not cover '
                             f'"{", ".join(unknown)}"')
                continue
            route = {"id": episode["id"], "phrase": phrase, "rewrite": episode["rewrite"], "carried": carried}
            norm = rewritten
            break
    parsed = parse(norm, pack)
    if route:           # "which ones are down": the rewrite names assets, the question still means the last list
        for word in ("which_ones", "ellipsis", "there"):
            if word in as_asked.said:
                parsed.said[word] = as_asked.said[word]
    if forced:
        pack.domain.apply_answer(parsed, forced)
    intent, reason = decide(parsed, session)
    return Reading(norm=norm, parsed=parsed, intent=intent, reason=reason, route=route, notes=notes)
