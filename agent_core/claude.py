"""Moved to ``agent_core.llm.claude``. This name is that same module, so old imports keep working."""
import sys

from .llm import claude as _moved

sys.modules[__name__] = _moved
