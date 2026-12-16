"""Moved to ``agent_core.llm``. This name, and ``.claude`` and ``.jev`` below it, are those same modules."""
import sys

from .llm import claude, jev

sys.modules[__name__], sys.modules[f"{__name__}.claude"], sys.modules[f"{__name__}.jev"] = sys.modules[claude.__package__], claude, jev
