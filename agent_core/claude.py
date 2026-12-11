"""Moved to ``agent_core.llm_planners.claude``. This name is that same module, so old imports keep working."""
import sys

from .llm_planners import claude as _moved

sys.modules[__name__] = _moved
