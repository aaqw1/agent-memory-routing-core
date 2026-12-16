"""Router & Handler: send a known request straight to its tools.

- ``rules``    question -> entities -> one intent: the reading steps every domain shares, and the
               checks; every word a rule uses is marked, and leftover words block the answer.
               A domain adds its own steps and its order of intents (``domains/<name>/reader.py``)
- ``learned``  phrasings solved before (approved through Eval) rewrite a question
               into a command the rules already understand
- ``route``    learned routes, then rules: one pure function the agent and Eval share
- ``handlers`` the answers every domain needs (help, a known gap, "can't answer") and the hooks a
               domain fills; its own handlers, one per intent, are in ``domains/<name>/handlers.py``

- ``check``    when the rules do not read every word: what to do with the one tool call an LLM proposes

When the rules do not read every word, the question goes to the optional LLM (off
in the demo), whose call ``check`` answers, confirms first or refuses; otherwise to an
explicit "can't answer" that Eval keeps for review.
"""
from .handlers import CoreHandlers
from .learned import LearnedRoutes
from .route import Reading, read
from .rules import Parsed, Reader, decide, option_reply, parse

def __getattr__(name: str):
    if name == "Handlers":      # the building handlers moved to domains/aec; loaded only when asked for here
        from ..domains.aec.handlers import Handlers
        return Handlers
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = ["CoreHandlers", "Handlers", "LearnedRoutes", "Parsed", "Reader", "Reading", "decide", "option_reply", "parse",
           "read"]
