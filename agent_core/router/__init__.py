"""Router & Handler: send a known request straight to its tools.

- ``rules``    question -> entities -> one intent, by a fixed, documented order;
               every word a rule uses is marked, and leftover words block the answer
- ``learned``  phrasings solved before (approved through Eval) rewrite a question
               into a command the rules already understand
- ``route``    learned routes, then rules: one pure function the agent and Eval share
- ``handlers`` one handler per intent; each answers only through MCP tool calls

When no rule matches, the question goes to the optional LLM planner (off in the
demo), and otherwise to an explicit "can't answer" that Eval keeps for review.
"""
from .handlers import CoreHandlers, Handlers
from .learned import LearnedRoutes
from .route import Reading, read
from .rules import Parsed, decide, option_reply, parse

__all__ = ["CoreHandlers", "Handlers", "LearnedRoutes", "Parsed", "Reading", "decide", "option_reply", "parse", "read"]
