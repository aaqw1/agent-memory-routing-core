"""Memory: what the agent knows before it calls a tool.

| part       | answers                          | lives in                   | changed by  |
|------------|----------------------------------|----------------------------|-------------|
| skill      | how do I answer this intent?     | pack/skill.md              | people      |
| semantic   | what does this word mean here?   | pack/glossary.json       | people, Eval|
| tool_calls | what did a tool just return?     | in process, short TTL      | every call  |
| session    | what are we talking about?       | the session dict           | every turn  |

None of it is a fact source. Facts come from MCP tool calls only; memory decides
which tool to call, with which arguments, and how to read the question.

The same four parts serve two readers. The rule router reads them as data
(aliases to match, a tool list to enforce, results to reuse, pronouns to
resolve). The LLM, when one is plugged in, is asked only when the rules did not
read every word: it gets the first two and the session, with the rules the handlers
count by, as its context (``routed_memory``), and the rules still check the call it returns.
"""
from .injected import injected_memory, routed_memory
from .semantic import SemanticMemory
from .session import new_session
from .skill import SkillMemory
from .tool_calls import ToolCallMemory

__all__ = ["SemanticMemory", "SkillMemory", "ToolCallMemory", "injected_memory", "new_session", "routed_memory"]
