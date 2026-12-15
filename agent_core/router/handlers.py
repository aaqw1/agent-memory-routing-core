"""Core handlers: the answers every domain needs, and the hooks a turn offers a domain.

A domain's handlers are one class with a ``do_<intent>(p)`` method per kind of
question it answers (for buildings: ``domains/aec/handlers.py``). The class
is mixed into the turn object, which supplies ``tool()``, ``say()``,
``label()``, ``step()``, ``session``, ``pack``, ``text``, ``lang`` and
``reading``.

A handler returns a dict: ``text`` (the reply) and, when it has them,
``items`` (chips), ``options`` (the answers to a question it asked) and
``remember`` (session keys for the next turn). Any other key it returns is
passed to ``viewer_action``.
"""
from __future__ import annotations

from typing import Any

from .rules import Parsed


class ToolResultError(Exception):
    """A tool answered, but not with what a handler can read. The turn says so; it is not read as "nothing"."""


class CoreHandlers:
    """The answers every domain needs. A domain's handlers build on this class."""

    # ------------------------------------------------ hooks a domain may fill
    def answer_to(self, pending: dict[str, Any], norm: str) -> dict[str, Any] | None:
        """Read this message as the answer to the open question ``pending``, or return None.

        What is returned goes to the domain's ``apply_answer``, which puts it
        into the reading of the question that was interrupted.
        """
        return None

    def trace_references(self, p: Parsed, intent: str) -> None:
        """Say in the trace what "it" or "them" pointed at in this turn."""

    def viewer_action(self, **shown: Any) -> dict[str, Any] | None:
        """What a viewer should show for this answer, from the extra keys the handler returned."""
        return None

    def ask(self, slot: str, question: str, options: list[str], **more: Any) -> None:
        """Leave a clarifying question open. The next message is offered to ``answer_to`` first."""
        self.session["pending"] = {"slot": slot, "question": question, "options": options, "text": self.text,
                                   "norm": self.reading.norm, "lang": self.lang, **more}
        if getattr(self, "call_in_use", None) and "call" not in more:
            # An LLM's call asked this: the reply completes that call. Re-reading the words would lose
            # what the LLM added to them.
            self.session["pending"]["call"] = self.call_in_use
        self.step("memory", "session", "asked a clarifying question and kept it open for the next turn",
                  {"options": options if len(options) <= 12 else f"{len(options)} options"})

    # -------------------------------------------------------------- handlers
    def do_help(self, p: Parsed) -> dict:
        lines = [f"- {name}: {pb['rules'][0] if pb['rules'] else ''}" for name, pb in self.pack.skill.playbooks.items()
                 if name not in ("help",)]
        return {"text": self.say("help_head") + "\n" + "\n".join(lines)}

    def do_known_gap(self, p: Parsed) -> dict:
        return {"text": p.gap.get(self.lang) or p.gap.get("en", "")}

    def do_fallback(self, p: Parsed) -> dict:
        """Say what stopped the answer: words not understood, words that could not be used, or nothing to go on."""
        quoted = lambda words: ", ".join(f'"{w}"' for w in words)
        if p.blocked == "unknown":
            return {"text": self.say("not_understood", words=quoted(p.unknown))}
        if p.blocked == "unused":
            return {"text": self.say("cannot_combine", words=quoted(p.unused))}
        if p.blocked == "referent":
            return {"text": self.say("no_referent", words=quoted(p.unused))}
        examples = self.pack.meta.get("examples", {}).get(self.lang) or self.pack.meta.get("examples", {}).get("en", [])
        lines = [self.say("cant_answer")]
        if p.unknown:
            lines.append(self.say("unknown_words", words=quoted(p.unknown)))
        return {"text": "\n".join(lines + [self.say("try_examples")] + [f"- {e}" for e in examples[:4]])}
