"""Moved to ``agent_core.systems.tandem.adapter``. This name is that same module, so old imports keep working."""
import sys

from ..systems.tandem import adapter as _moved

sys.modules[__name__] = _moved
