"""Moved to ``agent_core.llm.jev``. This name is that same module, so old imports keep working."""
import sys

from .llm import jev as _moved

sys.modules[__name__] = _moved
